#include "LevelBuilderMeshImporter.h"

#include "AssetImportTask.h"
#include "AssetRegistry/AssetRegistryModule.h"
#include "AssetToolsModule.h"
#include "Editor.h"
#include "Engine/StaticMesh.h"
#include "FileHelpers.h"
#include "IAssetTools.h"
#include "Materials/MaterialInterface.h"
#include "ObjectTools.h"
#include "PhysicsEngine/BodySetup.h"
#include "StaticMeshEditorSubsystem.h"

bool FLevelBuilderMeshImporter::Import(const TArray<FLevelBuilderMeshDesc>& Descs, const FString& MeshDir,
	TMap<FString, TObjectPtr<UStaticMesh>>& OutMeshes, FLevelBuilderResult& Result)
{
	TArray<UAssetImportTask*> Tasks;
	for (const FLevelBuilderMeshDesc& Desc : Descs)
	{
		if (Desc.File.IsEmpty())
		{
			continue;
		}
		if (!FPaths::FileExists(Desc.File))
		{
			Result.Error(FString::Printf(TEXT("FBX not found: %s"), *Desc.File));
			continue;
		}
		UAssetImportTask* Task = NewObject<UAssetImportTask>();
		Task->Filename = Desc.File;
		Task->DestinationPath = MeshDir;
		Task->DestinationName = Desc.Name;
		Task->bAutomated = true;
		Task->bReplaceExisting = true;
		Task->bSave = false;
		Tasks.Add(Task);
	}
	if (Result.HasErrors())
	{
		return false;
	}
	if (!Tasks.IsEmpty())
	{
		FAssetToolsModule::GetModule().Get().ImportAssetTasks(Tasks);
	}

	TSet<FString> Keep;
	TArray<UPackage*> ToSave;
	for (const FLevelBuilderMeshDesc& Desc : Descs)
	{
		const bool bImported = !Desc.File.IsEmpty();
		const FString Path = bImported ? FString::Printf(TEXT("%s/%s.%s"), *MeshDir, *Desc.Name, *Desc.Name) : Desc.Asset;
		UStaticMesh* Mesh = LoadObject<UStaticMesh>(nullptr, *Path);
		if (!Mesh)
		{
			Result.Error(FString::Printf(TEXT("mesh '%s' not loaded from %s"), *Desc.Name, *Path));
			continue;
		}
		OutMeshes.Add(Desc.Name, Mesh);
		if (!bImported)
		{
			continue; // 이미 있는 에셋(엔진 기본 메시 등)은 바꾸지 않는다
		}
		Keep.Add(Mesh->GetPackage()->GetName());
		if (SetupMesh(Mesh, Desc, Result))
		{
			ToSave.Add(Mesh->GetPackage());
		}
	}
	if (Result.HasErrors())
	{
		return false;
	}
	Result.Counts.Add(TEXT("ImportedMeshes"), ToSave.Num());
	Result.Counts.Add(TEXT("RemovedImportLeftovers"), DeleteLeftovers(MeshDir, Keep, Result));
	if (!ToSave.IsEmpty() && !UEditorLoadingAndSavingUtils::SavePackages(ToSave, false))
	{
		Result.Error(FString::Printf(TEXT("saving meshes in %s failed"), *MeshDir));
	}
	return !Result.HasErrors();
}

bool FLevelBuilderMeshImporter::SetupMesh(UStaticMesh* Mesh, const FLevelBuilderMeshDesc& Desc, FLevelBuilderResult& Result)
{
	UStaticMeshEditorSubsystem* Sms = GEditor->GetEditorSubsystem<UStaticMeshEditorSubsystem>();
	FMeshNaniteSettings Nanite = Mesh->GetNaniteSettings();
	Nanite.bEnabled = Desc.Nanite;
	Sms->SetNaniteSettings(Mesh, Nanite, true);

	if (!Desc.Materials.IsEmpty())
	{
		const TArray<FStaticMaterial>& Slots = Mesh->GetStaticMaterials();
		for (int32 i = 0; i < Slots.Num(); ++i)
		{
			const FString Slot = Slots[i].MaterialSlotName.ToString();
			const FString* MatPath = Desc.Materials.Find(Slot);
			if (!MatPath)
			{
				Result.Error(FString::Printf(TEXT("mesh '%s' material slot '%s' has no material in the manifest"), *Desc.Name, *Slot));
				return false;
			}
			UMaterialInterface* Mat = LoadObject<UMaterialInterface>(nullptr, **MatPath);
			if (!Mat)
			{
				Result.Error(FString::Printf(TEXT("mesh '%s' material '%s' not found"), *Desc.Name, **MatPath));
				return false;
			}
			Mesh->SetMaterial(i, Mat);
		}
	}

	Sms->RemoveCollisions(Mesh);
	UBodySetup* Body = Mesh->GetBodySetup();
	if (!Body)
	{
		Result.Error(FString::Printf(TEXT("mesh '%s' has no BodySetup"), *Desc.Name));
		return false;
	}
	if (Desc.Collision == TEXT("box"))
	{
		Sms->AddSimpleCollisions(Mesh, EScriptCollisionShapeType::Box);
		Body = Mesh->GetBodySetup();
		Body->Modify();
		Body->CollisionTraceFlag = CTF_UseDefault;
	}
	else if (Desc.Collision == TEXT("complex"))
	{
		// 개구부·틀 사이가 막히지 않게 렌더 메시 그대로 충돌
		Body->Modify();
		Body->CollisionTraceFlag = CTF_UseComplexAsSimple;
	}
	Body->InvalidatePhysicsData();
	Body->CreatePhysicsMeshes();
	Mesh->Modify();
	Mesh->MarkPackageDirty();
	return true;
}

int32 FLevelBuilderMeshImporter::DeleteLeftovers(const FString& MeshDir, const TSet<FString>& Keep, FLevelBuilderResult& Result)
{
	IAssetRegistry& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>("AssetRegistry").Get();
	TArray<FAssetData> Assets;
	Registry.GetAssetsByPath(FName(*MeshDir), Assets, true);
	TArray<UObject*> ToDelete;
	for (const FAssetData& Asset : Assets)
	{
		if (!Keep.Contains(Asset.PackageName.ToString()))
		{
			if (UObject* Obj = Asset.GetAsset())
			{
				ToDelete.Add(Obj);
			}
		}
	}
	if (ToDelete.IsEmpty())
	{
		return 0;
	}
	const int32 Deleted = ObjectTools::ForceDeleteObjects(ToDelete, false);
	if (Deleted != ToDelete.Num())
	{
		Result.Error(FString::Printf(TEXT("deleted %d of %d import leftovers in %s"), Deleted, ToDelete.Num(), *MeshDir));
	}
	return Deleted;
}
