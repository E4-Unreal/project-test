#pragma once

#include "CoreMinimal.h"
#include "LevelBuilderManifest.h"
#include "UObject/Object.h"
#include "OpeningBlueprintBuilder.generated.h"

class UBlueprint;
class USCS_Node;
class UStaticMesh;

/**
 * 문·창 BP 빌더(빌드 한 번에 객체 하나). 부품 메시 컴포넌트를 단 BP 를 만들고, 계약 구현체에 명세를 넘긴다.
 * 문·창만 양산할 때는 이것만 부른다. Python: o = unreal.new_object(unreal.OpeningBlueprintBuilder); o.load_descs(p); o.build()
 *
 * 갱신 순서: 기존 SCS 노드 정리 → 부품 추가 → 컴파일 → 명세 전달(생성 클래스 CDO·SCS 템플릿) → 컴파일·저장.
 * 같은 이름의 BP 가 있으면 갱신한다. 한 번의 빌드 안에서 같은 이름에 다른 내용이 오면 오류다.
 */
UCLASS(Blueprintable, BlueprintType)
class LEVELBUILDEREDITOR_API UOpeningBlueprintBuilder : public UObject
{
	GENERATED_BODY()

public:
	/** 명세 파일에서 Root·Meshes·Blueprints 만 읽는다 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	bool LoadDescs(const FString& Path);

	/** 직접 넘긴다. Root 아래 Meshes/·Blueprints/ 에 만든다 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	void SetDescs(const FString& InRoot, const TArray<FLevelBuilderMeshDesc>& InMeshes, const TArray<FOpeningBlueprintDesc>& InDescs);

	/** 이미 임포트한 메시를 쓴다(레벨 빌더가 부른다). 그러면 ImportMeshes 를 건너뛴다 */
	void SetImportedMeshes(const TMap<FString, TObjectPtr<UStaticMesh>>& InMeshes);

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FLevelBuilderResult Build();

	/** 만든 BP 의 오브젝트 경로. 없으면 빈 문자열 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FString GetBlueprintPath(FName BlueprintName) const;

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FLevelBuilderResult GetResult() const { return Result; }

	static FString BlueprintDir(const FString& Root) { return Root + TEXT("/Blueprints"); }
	static FString MeshDir(const FString& Root) { return Root + TEXT("/Meshes"); }

protected:
	virtual bool ImportMeshes();
	/** 부모 클래스를 정해 BP 를 만들거나(없으면) 불러온다(있으면 SCS 를 비운다) */
	virtual UBlueprint* CreateBlueprint(const FOpeningBlueprintDesc& Desc);
	virtual bool AddPartComponents(UBlueprint* Blueprint, const FOpeningBlueprintDesc& Desc);
	virtual bool AddOpeningComponent(UBlueprint* Blueprint, const FOpeningBlueprintDesc& Desc);
	/** 생성 클래스 CDO 와 SCS 템플릿의 구현체에 명세를 넘긴다. 넘긴 수(0 이면 실패) */
	virtual int32 DeliverSpec(UBlueprint* Blueprint, const FOpeningBlueprintDesc& Desc);

	UPROPERTY()
	FString Root;

	UPROPERTY()
	TArray<FLevelBuilderMeshDesc> Meshes;

	UPROPERTY()
	TArray<FOpeningBlueprintDesc> Descs;

	UPROPERTY()
	TMap<FString, TObjectPtr<UStaticMesh>> ImportedMeshes;

	UPROPERTY()
	TMap<FName, FString> BlueprintPaths;

	UPROPERTY()
	FLevelBuilderResult Result;

private:
	bool bMeshesGiven = false;
	bool BuildOne(const FOpeningBlueprintDesc& Desc);
	UClass* ResolveParentClass(const FOpeningBlueprintDesc& Desc);
	UClass* ResolveComponentClass(const FOpeningBlueprintDesc& Desc);
};
