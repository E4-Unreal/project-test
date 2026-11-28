#pragma once

#include "CoreMinimal.h"
#include "LevelBuilderManifest.h"
#include "UObject/Object.h"
#include "LevelBuilder.generated.h"

class AActor;
class UBlueprint;
class UOpeningBlueprintBuilder;
class UStaticMesh;
class UWorld;

/**
 * 레벨 빌더(빌드 한 번에 객체 하나). 조립 명세로 메시를 임포트하고, 고정 메시를 건물 원본 레벨 → Packed Level Actor 로 묶고,
 * 문·창 BP 를 만든 뒤(UOpeningBlueprintBuilder) 공간 레벨에 PLA·문·창·따로 두는 액터를 놓는다.
 * Python: b = unreal.new_object(unreal.LevelBuilder); b.load_manifest(p); b.build()
 *
 * 출력(Root 아래): Meshes/, LevelInstances/LI_<Asset>_Building(PLA 원본), LevelInstances/LI_<Asset>_Space,
 * Blueprints/BPP_<Asset>_Building, Blueprints/BP_*. Root 를 비우는 일은 부르는 쪽이 한다.
 */
UCLASS(Blueprintable, BlueprintType)
class LEVELBUILDEREDITOR_API ULevelBuilder : public UObject
{
	GENERATED_BODY()

public:
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	bool LoadManifest(const FString& Path);

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	void SetManifest(const FLevelBuilderManifest& InManifest) { Manifest = InManifest; }

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FLevelBuilderResult Build();

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FLevelBuilderResult GetResult() const { return Result; }

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FString GetBuildingLevelPath() const;

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FString GetSpaceLevelPath() const;

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FString GetPackedBlueprintPath() const;

protected:
	virtual bool ImportMeshes();
	virtual bool BuildPackedSourceLevel();
	virtual bool CreatePackedBlueprint();
	virtual bool BuildOpeningBlueprints();
	virtual bool BuildSpaceLevel();

	UPROPERTY()
	FLevelBuilderManifest Manifest;

	UPROPERTY()
	FLevelBuilderResult Result;

	UPROPERTY()
	TMap<FString, TObjectPtr<UStaticMesh>> ImportedMeshes;

	UPROPERTY()
	TObjectPtr<UOpeningBlueprintBuilder> OpeningBuilder;

private:
	AActor* SpawnPlacement(UWorld* World, const FLevelBuilderPlacement& Placement);
};
