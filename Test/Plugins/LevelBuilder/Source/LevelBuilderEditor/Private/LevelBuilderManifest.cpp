#include "LevelBuilderManifest.h"

#include "JsonObjectConverter.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/SecureHash.h"

void FLevelBuilderResult::Error(const FString& Text)
{
	Messages.Add(TEXT("error: ") + Text);
}

void FLevelBuilderResult::Warning(const FString& Text)
{
	Messages.Add(TEXT("warning: ") + Text);
}

void FLevelBuilderResult::Info(const FString& Text)
{
	Messages.Add(TEXT("info: ") + Text);
}

bool FLevelBuilderResult::HasErrors() const
{
	return Messages.ContainsByPredicate([](const FString& M) { return M.StartsWith(TEXT("error: ")); });
}

namespace LevelBuilderManifestIO
{
	bool Parse(const FString& Json, FLevelBuilderManifest& Out, FString& OutError)
	{
		Out = FLevelBuilderManifest();
		Out.SchemaVersion = 0;
		if (!FJsonObjectConverter::JsonObjectStringToUStruct(Json, &Out, 0, 0))
		{
			OutError = TEXT("manifest is not valid JSON for FLevelBuilderManifest");
			return false;
		}
		if (Out.SchemaVersion != FLevelBuilderManifest::CurrentSchemaVersion)
		{
			OutError = FString::Printf(TEXT("SchemaVersion %d is not supported (expected %d)"), Out.SchemaVersion,
				FLevelBuilderManifest::CurrentSchemaVersion);
			return false;
		}
		return true;
	}

	bool Load(const FString& Path, FLevelBuilderManifest& Out, FString& OutError)
	{
		FString Json;
		if (!FFileHelper::LoadFileToString(Json, *Path))
		{
			OutError = FString::Printf(TEXT("cannot read manifest %s"), *Path);
			return false;
		}
		return Parse(Json, Out, OutError);
	}

	FString ToJson(const FLevelBuilderManifest& Manifest)
	{
		FString Json;
		FJsonObjectConverter::UStructToJsonObjectString(Manifest, Json);
		return Json;
	}

	bool Validate(const FLevelBuilderManifest& M, TArray<FString>& OutErrors)
	{
		const int32 Before = OutErrors.Num();
		const bool bRootOk = M.Root.StartsWith(TEXT("/Game/")) && !M.Root.Contains(TEXT(".."))
			&& !M.Root.EndsWith(TEXT("/")) && FPackageName::IsValidLongPackageName(M.Root);
		if (!bRootOk)
		{
			OutErrors.Add(FString::Printf(TEXT("Root '%s' must be a valid package path under /Game/ without '..'"), *M.Root));
		}

		TSet<FString> MeshNames;
		for (const FLevelBuilderMeshDesc& Mesh : M.Meshes)
		{
			if (Mesh.Name.IsEmpty() || !FName::IsValidXName(Mesh.Name, INVALID_OBJECTNAME_CHARACTERS))
			{
				OutErrors.Add(FString::Printf(TEXT("mesh name '%s' is not a valid asset name"), *Mesh.Name));
			}
			if (MeshNames.Contains(Mesh.Name))
			{
				OutErrors.Add(FString::Printf(TEXT("mesh '%s' listed twice"), *Mesh.Name));
			}
			MeshNames.Add(Mesh.Name);
			if (Mesh.File.IsEmpty() && Mesh.Asset.IsEmpty())
			{
				OutErrors.Add(FString::Printf(TEXT("mesh '%s' has neither File nor Asset"), *Mesh.Name));
			}
			if (Mesh.Collision != TEXT("complex") && Mesh.Collision != TEXT("box") && Mesh.Collision != TEXT("none"))
			{
				OutErrors.Add(FString::Printf(TEXT("mesh '%s' collision '%s' (complex|box|none)"), *Mesh.Name, *Mesh.Collision));
			}
		}

		TSet<FName> BlueprintNames;
		for (const FOpeningBlueprintDesc& Desc : M.Blueprints)
		{
			if (Desc.BlueprintName.IsNone() || !FName::IsValidXName(Desc.BlueprintName.ToString(), INVALID_OBJECTNAME_CHARACTERS))
			{
				OutErrors.Add(FString::Printf(TEXT("blueprint name '%s' is not a valid asset name"), *Desc.BlueprintName.ToString()));
			}
			if (BlueprintNames.Contains(Desc.BlueprintName))
			{
				OutErrors.Add(FString::Printf(TEXT("blueprint '%s' listed twice"), *Desc.BlueprintName.ToString()));
			}
			BlueprintNames.Add(Desc.BlueprintName);
			TSet<FName> PartNames;
			for (const FOpeningPartDesc& Part : Desc.Parts)
			{
				if (!MeshNames.Contains(Part.Mesh))
				{
					OutErrors.Add(FString::Printf(TEXT("blueprint '%s' part '%s' uses unknown mesh '%s'"),
						*Desc.BlueprintName.ToString(), *Part.Name.ToString(), *Part.Mesh));
				}
				if (!Part.Parent.IsNone() && !PartNames.Contains(Part.Parent))
				{
					OutErrors.Add(FString::Printf(TEXT("blueprint '%s' part '%s' parent '%s' must come earlier"),
						*Desc.BlueprintName.ToString(), *Part.Name.ToString(), *Part.Parent.ToString()));
				}
				PartNames.Add(Part.Name);
			}
			for (const FLevelBuilderPartSpec& SpecPart : Desc.Spec.Parts)
			{
				if (!PartNames.Contains(SpecPart.ComponentName))
				{
					OutErrors.Add(FString::Printf(TEXT("blueprint '%s' spec part '%s' is not a part"),
						*Desc.BlueprintName.ToString(), *SpecPart.ComponentName.ToString()));
				}
			}
		}

		auto CheckPlacements = [&](const TArray<FLevelBuilderPlacement>& List, const TCHAR* What)
		{
			for (const FLevelBuilderPlacement& P : List)
			{
				if (!P.Mesh.IsEmpty() && !MeshNames.Contains(P.Mesh))
				{
					OutErrors.Add(FString::Printf(TEXT("%s '%s' uses unknown mesh '%s'"), What, *P.Label, *P.Mesh));
				}
				if (P.Mesh.IsEmpty() && P.Light != TEXT("rect"))
				{
					OutErrors.Add(FString::Printf(TEXT("%s '%s' has no mesh and light '%s' (rect)"), What, *P.Label, *P.Light));
				}
				if (P.Mobility != TEXT("Static") && P.Mobility != TEXT("Movable"))
				{
					OutErrors.Add(FString::Printf(TEXT("%s '%s' mobility '%s' (Static|Movable)"), What, *P.Label, *P.Mobility));
				}
			}
		};
		CheckPlacements(M.Packed, TEXT("packed"));
		CheckPlacements(M.Loose, TEXT("loose"));
		for (const FLevelBuilderPlacement& P : M.Packed)
		{
			if (P.Mesh.IsEmpty() || !P.AttachTo.IsEmpty())
			{
				OutErrors.Add(FString::Printf(TEXT("packed '%s' must be a mesh without AttachTo"), *P.Label));
			}
		}
		for (const FLevelBuilderOpeningPlacement& O : M.Openings)
		{
			if (!BlueprintNames.Contains(O.BlueprintName))
			{
				OutErrors.Add(FString::Printf(TEXT("opening '%s' uses unknown blueprint '%s'"), *O.Id.ToString(),
					*O.BlueprintName.ToString()));
			}
		}
		return OutErrors.Num() == Before;
	}

	FString Fingerprint(const FOpeningBlueprintDesc& Desc)
	{
		FString Json;
		FJsonObjectConverter::UStructToJsonObjectString(Desc, Json, 0, 0, 0, nullptr, false);
		return FMD5::HashAnsiString(*Json);
	}
}
