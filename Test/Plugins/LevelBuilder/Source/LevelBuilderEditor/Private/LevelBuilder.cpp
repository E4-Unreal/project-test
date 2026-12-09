#include "LevelBuilder.h"

#include "Components/InstancedStaticMeshComponent.h"
#include "Components/RectLightComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/Blueprint.h"
#include "Engine/SCS_Node.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/CollisionProfile.h"
#include "Engine/RectLight.h"
#include "Engine/StaticMesh.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "FileHelpers.h"
#include "LevelBuilderLog.h"
#include "LevelBuilderMeshImporter.h"
#include "LevelBuilderRootGuard.h"
#include "OpeningBlueprintBuilder.h"
#include "PackedLevelActor/PackedLevelActorBuilder.h"

namespace
{
	FString AssetPath(const FString& PackagePath)
	{
		return PackagePath + TEXT(".") + FPackageName::GetShortName(PackagePath);
	}

	void Decorate(AActor* Actor, const FString& Label, const FString& Folder, const TArray<FName>& Tags)
	{
		Actor->SetActorLabel(Label);
		Actor->SetFolderPath(FName(*Folder));
		Actor->Tags = Tags;
	}

	/** PLA BP 의 SCS 템플릿(ISM)의 인스턴스 총수(엔진 PLA 빌더는 묶은 ISM 을 SCS 노드로 넣는다) */
	int32 CountInstances(const UBlueprint* Packed)
	{
		int32 Total = 0;
		for (const USCS_Node* Node : Packed->SimpleConstructionScript->GetAllNodes())
		{
			if (const auto* Ism = Node ? Cast<UInstancedStaticMeshComponent>(Node->ComponentTemplate) : nullptr)
			{
				Total += Ism->GetInstanceCount();
			}
		}
		return Total;
	}
}

bool ULevelBuilder::LoadManifest(const FString& Path)
{
	FString Error;
	if (!LevelBuilderManifestIO::Load(Path, Manifest, Error))
	{
		Result = FLevelBuilderResult();
		Result.Error(Error);
		return false;
	}
	return true;
}

FString ULevelBuilder::GetBuildingLevelPath() const
{
	return FString::Printf(TEXT("%s/LevelInstances/LI_%s_Building"), *Manifest.Root, *Manifest.AssetName);
}

FString ULevelBuilder::GetSpaceLevelPath() const
{
	return FString::Printf(TEXT("%s/LevelInstances/LI_%s_Space"), *Manifest.Root, *Manifest.AssetName);
}

FString ULevelBuilder::GetPackedBlueprintPath() const
{
	return FString::Printf(TEXT("%s/BPP_%s_Building"), *UOpeningBlueprintBuilder::BlueprintDir(Manifest.Root), *Manifest.AssetName);
}

FLevelBuilderResult ULevelBuilder::Build()
{
	FLevelBuilderRootGuard Guard(this);
	Result = FLevelBuilderResult();
	TArray<FString> Errors;
	if (Manifest.AssetName.IsEmpty() || !FName::IsValidXName(Manifest.AssetName, INVALID_OBJECTNAME_CHARACTERS))
	{
		Errors.Add(FString::Printf(TEXT("AssetName '%s' is not a valid asset name"), *Manifest.AssetName));
	}
	if (Manifest.Packed.IsEmpty())
	{
		Errors.Add(TEXT("manifest has no Packed placements"));
	}
	LevelBuilderManifestIO::Validate(Manifest, Errors);
	for (const FString& E : Errors)
	{
		Result.Error(E);
	}
	const bool bOk = Errors.IsEmpty() && ImportMeshes() && BuildPackedSourceLevel() && CreatePackedBlueprint()
		&& BuildOpeningBlueprints() && BuildSpaceLevel();
	Result.bSuccess = bOk && !Result.HasErrors();
	UE_LOG(LogLevelBuilder, Display, TEXT("LevelBuilder %s: success=%d"), *Manifest.AssetName, Result.bSuccess);
	for (const FString& M : Result.Messages)
	{
		UE_LOG(LogLevelBuilder, Display, TEXT("  %s"), *M);
	}
	return Result;
}

bool ULevelBuilder::ImportMeshes()
{
	return FLevelBuilderMeshImporter::Import(Manifest.Meshes, UOpeningBlueprintBuilder::MeshDir(Manifest.Root), ImportedMeshes, Result);
}

AActor* ULevelBuilder::SpawnPlacement(UWorld* World, const FLevelBuilderPlacement& P)
{
	FActorSpawnParameters Params;
	Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;
	AActor* Actor = nullptr;
	if (P.Mesh.IsEmpty())
	{
		ARectLight* Light = World->SpawnActor<ARectLight>(P.Location, P.Rotation, Params);
		URectLightComponent* Comp = Light ? Light->RectLightComponent.Get() : nullptr;
		if (Comp)
		{
			Comp->SetMobility(EComponentMobility::Movable); // Lumen: 굽는 조명 없음
			Comp->SetIntensityUnits(ELightUnits::Lumens);
			Comp->SetIntensity(P.LightLumens);
			Comp->SetSourceWidth(P.LightWidthCm);
			Comp->SetSourceHeight(P.LightHeightCm);
			Comp->SetAttenuationRadius(P.LightRadiusCm);
		}
		Actor = Light;
	}
	else
	{
		AStaticMeshActor* MeshActor = World->SpawnActor<AStaticMeshActor>(P.Location, P.Rotation, Params);
		if (MeshActor)
		{
			UStaticMeshComponent* Comp = MeshActor->GetStaticMeshComponent();
			Comp->SetMobility(P.Mobility == TEXT("Movable") ? EComponentMobility::Movable : EComponentMobility::Static);
			Comp->SetStaticMesh(ImportedMeshes.FindRef(P.Mesh));
			const FLevelBuilderMeshDesc* Desc = Manifest.Meshes.FindByPredicate(
				[&](const FLevelBuilderMeshDesc& M) { return M.Name == P.Mesh; });
			if (Desc && Desc->Collision == TEXT("none"))
			{
				Comp->SetCollisionProfileName(UCollisionProfile::NoCollision_ProfileName);
				Comp->SetCollisionEnabled(ECollisionEnabled::NoCollision);
			}
		}
		Actor = MeshActor;
	}
	if (!Actor)
	{
		Result.Error(FString::Printf(TEXT("spawning %s failed"), *P.Label));
		return nullptr;
	}
	Decorate(Actor, P.Label, P.Folder, P.Tags);
	return Actor;
}

bool ULevelBuilder::BuildPackedSourceLevel()
{
	UWorld* World = UEditorLoadingAndSavingUtils::NewBlankMap(false);
	if (!World)
	{
		Result.Error(TEXT("NewBlankMap failed (building source level)"));
		return false;
	}
	for (const FLevelBuilderPlacement& P : Manifest.Packed)
	{
		SpawnPlacement(World, P);
	}
	if (Result.HasErrors())
	{
		return false;
	}
	if (!UEditorLoadingAndSavingUtils::SaveMap(World, GetBuildingLevelPath()))
	{
		Result.Error(FString::Printf(TEXT("saving %s failed"), *GetBuildingLevelPath()));
		return false;
	}
	Result.Counts.Add(TEXT("PackedPlacements"), Manifest.Packed.Num());
	return true;
}

bool ULevelBuilder::CreatePackedBlueprint()
{
	const TSoftObjectPtr<UWorld> Source{FSoftObjectPath(AssetPath(GetBuildingLevelPath()))};
	const TSoftObjectPtr<UBlueprint> Target{FSoftObjectPath(AssetPath(GetPackedBlueprintPath()))};
	// BP 가 없으면 엔진이 "다른 이름으로 저장" 모달 창을 띄우므로, 대화창 없는 함수로 먼저 만든다
	if (!Target.LoadSynchronous() && !FPackedLevelActorBuilder::CreatePackedLevelActorBlueprint(Target, Source, false))
	{
		Result.Error(FString::Printf(TEXT("creating %s failed"), *GetPackedBlueprintPath()));
		return false;
	}
	if (!FPackedLevelActorBuilder::CreateDefaultBuilder()->CreateOrUpdateBlueprint(Source, Target, true, false))
	{
		Result.Error(FString::Printf(TEXT("packing %s into %s failed"), *GetBuildingLevelPath(), *GetPackedBlueprintPath()));
		return false;
	}
	UBlueprint* Packed = Target.LoadSynchronous();
	if (!Packed || !Packed->GeneratedClass || !Packed->SimpleConstructionScript)
	{
		Result.Error(FString::Printf(TEXT("packed blueprint %s not found"), *GetPackedBlueprintPath()));
		return false;
	}
	// "not packed" 로그 대신 인스턴스 총수로 빠진 메시가 없는지 본다
	const int32 Instances = CountInstances(Packed);
	Result.Counts.Add(TEXT("PackedInstances"), Instances);
	if (Instances != Manifest.Packed.Num())
	{
		Result.Error(FString::Printf(TEXT("packed instances %d != packed placements %d"), Instances, Manifest.Packed.Num()));
		return false;
	}
	return true;
}

bool ULevelBuilder::BuildOpeningBlueprints()
{
	OpeningBuilder = NewObject<UOpeningBlueprintBuilder>(this);
	OpeningBuilder->SetDescs(Manifest.Root, Manifest.Meshes, Manifest.Blueprints);
	OpeningBuilder->SetImportedMeshes(ImportedMeshes);
	const FLevelBuilderResult Sub = OpeningBuilder->Build();
	Result.Messages.Append(Sub.Messages);
	for (const TPair<FName, int32>& C : Sub.Counts)
	{
		Result.Counts.Add(C.Key, C.Value);
	}
	return Sub.bSuccess;
}

bool ULevelBuilder::BuildSpaceLevel()
{
	UWorld* World = UEditorLoadingAndSavingUtils::NewBlankMap(false);
	if (!World)
	{
		Result.Error(TEXT("NewBlankMap failed (space level)"));
		return false;
	}
	FActorSpawnParameters Params;
	Params.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	UBlueprint* Packed = LoadObject<UBlueprint>(nullptr, *AssetPath(GetPackedBlueprintPath()));
	AActor* Building = Packed ? World->SpawnActor<AActor>(Packed->GeneratedClass, FTransform::Identity, Params) : nullptr;
	if (!Building)
	{
		Result.Error(TEXT("spawning the packed building failed"));
		return false;
	}
	Decorate(Building, Manifest.BuildingLabel, Manifest.BuildingFolder, Manifest.BuildingTags);

	int32 Openings = 0;
	for (const FLevelBuilderOpeningPlacement& O : Manifest.Openings)
	{
		const FString Path = OpeningBuilder->GetBlueprintPath(O.BlueprintName);
		UBlueprint* Blueprint = Path.IsEmpty() ? nullptr : LoadObject<UBlueprint>(nullptr, *Path);
		AActor* Actor = Blueprint ? World->SpawnActor<AActor>(Blueprint->GeneratedClass, FTransform(O.Rotation, O.Location), Params) : nullptr;
		if (!Actor)
		{
			Result.Error(FString::Printf(TEXT("spawning opening %s (%s) failed"), *O.Id.ToString(), *O.BlueprintName.ToString()));
			continue;
		}
		Decorate(Actor, O.Label.IsEmpty() ? O.Id.ToString() : O.Label, O.Folder, O.Tags);
		++Openings;
	}

	TMap<FString, AActor*> LooseByLabel;
	for (const FLevelBuilderPlacement& P : Manifest.Loose)
	{
		if (AActor* Actor = SpawnPlacement(World, P))
		{
			LooseByLabel.Add(P.Label, Actor);
		}
	}
	for (const FLevelBuilderPlacement& P : Manifest.Loose)
	{
		if (P.AttachTo.IsEmpty())
		{
			continue;
		}
		AActor* Child = LooseByLabel.FindRef(P.Label);
		AActor* Parent = LooseByLabel.FindRef(P.AttachTo);
		if (!Child || !Parent)
		{
			Result.Error(FString::Printf(TEXT("loose %s: attach target %s not found"), *P.Label, *P.AttachTo));
			continue;
		}
		Child->AttachToActor(Parent, FAttachmentTransformRules::KeepWorldTransform);
	}
	if (Result.HasErrors())
	{
		return false;
	}
	if (!UEditorLoadingAndSavingUtils::SaveMap(World, GetSpaceLevelPath()))
	{
		Result.Error(FString::Printf(TEXT("saving %s failed"), *GetSpaceLevelPath()));
		return false;
	}
	Result.Counts.Add(TEXT("Openings"), Openings);
	Result.Counts.Add(TEXT("Loose"), LooseByLabel.Num());
	return true;
}
