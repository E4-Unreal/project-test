#include "OpeningBlueprintBuilder.h"

#include "AssetRegistry/AssetRegistryModule.h"
#include "Components/SceneComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Engine/Blueprint.h"
#include "Engine/BlueprintGeneratedClass.h"
#include "Engine/CollisionProfile.h"
#include "Engine/SCS_Node.h"
#include "Engine/SimpleConstructionScript.h"
#include "Engine/StaticMesh.h"
#include "FileHelpers.h"
#include "GameFramework/Actor.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "LevelBuilderLog.h"
#include "LevelBuilderMeshImporter.h"
#include "LevelBuilderRootGuard.h"
#include "LevelBuilderSettings.h"
#include "Misc/PackageName.h"
#include "UObject/Package.h"
#include "UObject/Script.h"

namespace
{
	const FName RootNodeName(TEXT("Root"));
	const FName OpeningNodeName(TEXT("Opening"));

	bool CompileOk(UBlueprint* Blueprint, FLevelBuilderResult& Result)
	{
		FKismetEditorUtilities::CompileBlueprint(Blueprint, EBlueprintCompileOptions::SkipGarbageCollection);
		if (Blueprint->Status == BS_Error || !Blueprint->GeneratedClass)
		{
			Result.Error(FString::Printf(TEXT("blueprint %s failed to compile"), *Blueprint->GetName()));
			return false;
		}
		return true;
	}
}

bool UOpeningBlueprintBuilder::LoadDescs(const FString& Path)
{
	FLevelBuilderManifest Manifest;
	FString Error;
	if (!LevelBuilderManifestIO::Load(Path, Manifest, Error))
	{
		Result = FLevelBuilderResult();
		Result.Error(Error);
		return false;
	}
	SetDescs(Manifest.Root, Manifest.Meshes, Manifest.Blueprints);
	return true;
}

void UOpeningBlueprintBuilder::SetDescs(const FString& InRoot, const TArray<FLevelBuilderMeshDesc>& InMeshes,
	const TArray<FOpeningBlueprintDesc>& InDescs)
{
	Root = InRoot;
	Meshes = InMeshes;
	Descs = InDescs;
}

void UOpeningBlueprintBuilder::SetImportedMeshes(const TMap<FString, TObjectPtr<UStaticMesh>>& InMeshes)
{
	ImportedMeshes = InMeshes;
	bMeshesGiven = true;
}

FString UOpeningBlueprintBuilder::GetBlueprintPath(FName BlueprintName) const
{
	const FString* Path = BlueprintPaths.Find(BlueprintName);
	return Path ? *Path : FString();
}

FLevelBuilderResult UOpeningBlueprintBuilder::Build()
{
	FLevelBuilderRootGuard Guard(this);
	Result = FLevelBuilderResult();
	BlueprintPaths.Reset();

	FLevelBuilderManifest Check;
	Check.Root = Root;
	Check.Meshes = Meshes;
	Check.Blueprints = Descs;
	TArray<FString> Errors;
	if (!LevelBuilderManifestIO::Validate(Check, Errors))
	{
		for (const FString& E : Errors)
		{
			Result.Error(E);
		}
		return Result;
	}
	if (!bMeshesGiven && !ImportMeshes())
	{
		return Result;
	}

	TMap<FName, FString> Fingerprints;
	int32 Built = 0;
	for (const FOpeningBlueprintDesc& Desc : Descs)
	{
		const FString Print = LevelBuilderManifestIO::Fingerprint(Desc);
		if (const FString* Seen = Fingerprints.Find(Desc.BlueprintName))
		{
			if (*Seen != Print)
			{
				Result.Error(FString::Printf(TEXT("blueprint %s given twice with different content"), *Desc.BlueprintName.ToString()));
			}
			continue;
		}
		Fingerprints.Add(Desc.BlueprintName, Print);
		Built += BuildOne(Desc) ? 1 : 0;
	}
	Result.Counts.Add(TEXT("Blueprints"), Built);
	Result.bSuccess = !Result.HasErrors();
	UE_LOG(LogLevelBuilder, Display, TEXT("OpeningBlueprintBuilder: %d blueprints, success=%d"), Built, Result.bSuccess);
	return Result;
}

bool UOpeningBlueprintBuilder::ImportMeshes()
{
	return FLevelBuilderMeshImporter::Import(Meshes, MeshDir(Root), ImportedMeshes, Result);
}

bool UOpeningBlueprintBuilder::BuildOne(const FOpeningBlueprintDesc& Desc)
{
	UBlueprint* Blueprint = CreateBlueprint(Desc);
	if (!Blueprint)
	{
		return false;
	}
	if (!AddPartComponents(Blueprint, Desc) || !AddOpeningComponent(Blueprint, Desc) || !CompileOk(Blueprint, Result))
	{
		return false;
	}
	const int32 Delivered = DeliverSpec(Blueprint, Desc);
	if (Delivered == 0)
	{
		Result.Error(FString::Printf(TEXT("%s: no ILevelBuilderOpening implementer on the class or its components"),
			*Blueprint->GetName()));
		return false;
	}
	if (Delivered > 1)
	{
		Result.Warning(FString::Printf(TEXT("%s: spec delivered to %d implementers"), *Blueprint->GetName(), Delivered));
	}
	Result.Counts.FindOrAdd(TEXT("SpecDeliveries")) += Delivered;
	if (!CompileOk(Blueprint, Result))
	{
		return false;
	}
	Blueprint->MarkPackageDirty();
	if (!UEditorLoadingAndSavingUtils::SavePackages({Blueprint->GetPackage()}, false))
	{
		Result.Error(FString::Printf(TEXT("saving %s failed"), *Blueprint->GetPathName()));
		return false;
	}
	BlueprintPaths.Add(Desc.BlueprintName, Blueprint->GetPathName());
	return true;
}

UClass* UOpeningBlueprintBuilder::ResolveParentClass(const FOpeningBlueprintDesc& Desc)
{
	const ULevelBuilderSettings* Settings = GetDefault<ULevelBuilderSettings>();
	UClass* Class = nullptr;
	if (Desc.ParentClass.IsValid())
	{
		Class = Desc.ParentClass.TryLoadClass<UObject>();
	}
	else
	{
		const TSoftClassPtr<AActor>& Default =
			Desc.Kind == ELevelBuilderOpeningKind::Window ? Settings->WindowParentClass : Settings->DoorParentClass;
		Class = Default.LoadSynchronous();
	}
	if (!Class || !Class->IsChildOf(AActor::StaticClass()))
	{
		Result.Error(FString::Printf(TEXT("%s: parent class '%s' is not an Actor class or cannot be loaded"),
			*Desc.BlueprintName.ToString(), *Desc.ParentClass.ToString()));
		return nullptr;
	}
	return Class;
}

UClass* UOpeningBlueprintBuilder::ResolveComponentClass(const FOpeningBlueprintDesc& Desc)
{
	if (Desc.ComponentClass.IsValid())
	{
		UClass* Class = Desc.ComponentClass.TryLoadClass<UObject>();
		if (!Class || !Class->IsChildOf(UActorComponent::StaticClass()))
		{
			Result.Error(FString::Printf(TEXT("%s: component class '%s' is not an ActorComponent class or cannot be loaded"),
				*Desc.BlueprintName.ToString(), *Desc.ComponentClass.ToString()));
		}
		return Class && Class->IsChildOf(UActorComponent::StaticClass()) ? Class : nullptr;
	}
	return GetDefault<ULevelBuilderSettings>()->OpeningComponentClass.LoadSynchronous();
}

UBlueprint* UOpeningBlueprintBuilder::CreateBlueprint(const FOpeningBlueprintDesc& Desc)
{
	UClass* Parent = ResolveParentClass(Desc);
	if (!Parent)
	{
		return nullptr;
	}
	const FString Name = Desc.BlueprintName.ToString();
	const FString PackageName = BlueprintDir(Root) / Name;
	UBlueprint* Blueprint = nullptr;
	if (FPackageName::DoesPackageExist(PackageName))
	{
		Blueprint = LoadObject<UBlueprint>(nullptr, *(PackageName + TEXT(".") + Name));
	}
	if (Blueprint)
	{
		Blueprint->Modify();
		if (Blueprint->ParentClass != Parent)
		{
			Blueprint->ParentClass = Parent;
		}
		USimpleConstructionScript* Scs = Blueprint->SimpleConstructionScript;
		const TArray<USCS_Node*> Roots = Scs->GetRootNodes();
		for (USCS_Node* Node : Roots)
		{
			Scs->RemoveNode(Node, false);
		}
		Result.Info(FString::Printf(TEXT("%s: updated"), *Name));
		return Blueprint;
	}
	UPackage* Package = CreatePackage(*PackageName);
	Blueprint = FKismetEditorUtilities::CreateBlueprint(Parent, Package, Desc.BlueprintName, BPTYPE_Normal,
		UBlueprint::StaticClass(), UBlueprintGeneratedClass::StaticClass());
	if (!Blueprint)
	{
		Result.Error(FString::Printf(TEXT("%s: CreateBlueprint failed"), *Name));
		return nullptr;
	}
	FAssetRegistryModule::AssetCreated(Blueprint);
	return Blueprint;
}

bool UOpeningBlueprintBuilder::AddPartComponents(UBlueprint* Blueprint, const FOpeningBlueprintDesc& Desc)
{
	USimpleConstructionScript* Scs = Blueprint->SimpleConstructionScript;
	const AActor* ParentCdo = Blueprint->ParentClass->GetDefaultObject<AActor>();
	USceneComponent* NativeRoot = ParentCdo ? ParentCdo->GetRootComponent() : nullptr;

	USCS_Node* RootNode = nullptr;
	if (!NativeRoot)
	{
		RootNode = Scs->CreateNode(USceneComponent::StaticClass(), RootNodeName);
		Cast<USceneComponent>(RootNode->ComponentTemplate)->SetMobility(EComponentMobility::Static);
		Scs->AddNode(RootNode);
	}

	TMap<FString, const FLevelBuilderMeshDesc*> MeshDescs;
	for (const FLevelBuilderMeshDesc& M : Meshes)
	{
		MeshDescs.Add(M.Name, &M);
	}
	TMap<FName, USCS_Node*> Nodes;
	for (const FOpeningPartDesc& Part : Desc.Parts)
	{
		const TObjectPtr<UStaticMesh>* Mesh = ImportedMeshes.Find(Part.Mesh);
		if (!Mesh || !*Mesh)
		{
			Result.Error(FString::Printf(TEXT("%s part %s: mesh %s not imported"), *Desc.BlueprintName.ToString(),
				*Part.Name.ToString(), *Part.Mesh));
			return false;
		}
		USCS_Node* Node = Scs->CreateNode(UStaticMeshComponent::StaticClass(), Part.Name);
		UStaticMeshComponent* Template = Cast<UStaticMeshComponent>(Node->ComponentTemplate);
		Template->SetStaticMesh(*Mesh);
		Template->SetRelativeLocation_Direct(Part.Location);
		Template->SetRelativeRotation_Direct(Part.Rotation);
		Template->SetMobility(Part.Movable ? EComponentMobility::Movable : EComponentMobility::Static);
		const FLevelBuilderMeshDesc* const* MeshDesc = MeshDescs.Find(Part.Mesh);
		if (MeshDesc && (*MeshDesc)->Collision == TEXT("none"))
		{
			Template->SetCollisionProfileName(UCollisionProfile::NoCollision_ProfileName);
		}

		if (USCS_Node** ParentNode = Nodes.Find(Part.Parent))
		{
			(*ParentNode)->AddChildNode(Node);
		}
		else if (RootNode)
		{
			RootNode->AddChildNode(Node);
		}
		else
		{
			Node->SetParent(NativeRoot);
			Scs->AddNode(Node);
		}
		Nodes.Add(Part.Name, Node);
	}
	Result.Counts.FindOrAdd(TEXT("PartComponents")) += Desc.Parts.Num();
	return true;
}

bool UOpeningBlueprintBuilder::AddOpeningComponent(UBlueprint* Blueprint, const FOpeningBlueprintDesc& Desc)
{
	UClass* Class = ResolveComponentClass(Desc);
	if (Result.HasErrors())
	{
		return false;
	}
	if (!Class)
	{
		return true; // 액터 방식 게임: 부모가 계약을 구현한다
	}
	USimpleConstructionScript* Scs = Blueprint->SimpleConstructionScript;
	Scs->AddNode(Scs->CreateNode(Class, OpeningNodeName));
	return true;
}

int32 UOpeningBlueprintBuilder::DeliverSpec(UBlueprint* Blueprint, const FOpeningBlueprintDesc& Desc)
{
	FLevelBuilderOpeningSpec Spec = Desc.Spec;
	Spec.Version = FLevelBuilderOpeningSpec::CurrentVersion;
	Spec.Id = Desc.BlueprintName;
	Spec.Kind = Desc.Kind;

	FEditorScriptExecutionGuard ScriptGuard; // 블루프린트로 구현한 경우
	int32 Delivered = 0;
	auto Deliver = [&](UObject* Target)
	{
		Target->Modify();
		ILevelBuilderOpening::Execute_ApplyOpeningSpec(Target, Spec);
		++Delivered;
	};

	// 생성 클래스의 CDO(부모 클래스 CDO 에는 쓰지 않는다: 같은 부모의 모든 BP 로 샌다)
	UObject* Cdo = Blueprint->GeneratedClass->GetDefaultObject();
	if (Cdo->Implements<ULevelBuilderOpening>())
	{
		Deliver(Cdo);
	}
	// CDO 의 네이티브 기본 컴포넌트(부모 C++ 클래스가 만든 것)
	if (const AActor* ActorCdo = Cast<AActor>(Cdo))
	{
		for (UActorComponent* Comp : ActorCdo->GetComponents())
		{
			if (Comp && Comp->Implements<ULevelBuilderOpening>())
			{
				Deliver(Comp);
			}
		}
	}
	// 이 BP 의 SCS 템플릿
	for (USCS_Node* Node : Blueprint->SimpleConstructionScript->GetAllNodes())
	{
		UActorComponent* Template = Node ? Node->ComponentTemplate.Get() : nullptr;
		if (Template && Template->Implements<ULevelBuilderOpening>())
		{
			Deliver(Template);
		}
	}
	return Delivered;
}
