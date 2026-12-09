// 조립 명세(JSON) 형식. FJsonObjectConverter 로 읽으므로 키는 필드 이름이다(대소문자 무시).
// 같은 형식을 Python levelbuilder/lb_plan/manifest.py 가 쓴다. 바꾸면 SchemaVersion 을 올린다.

#pragma once

#include "CoreMinimal.h"
#include "LevelBuilderOpeningContract.h"
#include "UObject/SoftObjectPath.h"
#include "LevelBuilderManifest.generated.h"

/** 메시 하나: FBX 파일을 임포트하거나 이미 있는 메시 에셋을 쓴다 */
USTRUCT(BlueprintType)
struct LEVELBUILDEREDITOR_API FLevelBuilderMeshDesc
{
	GENERATED_BODY()

	/** 에셋 이름(SM_…). 다른 항목은 이 이름으로 가리킨다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Name;

	/** FBX 절대 경로. 비면 Asset 을 쓴다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString File;

	/** 이미 있는 메시 에셋 경로(/Engine/BasicShapes/Cube 등). File 이 있으면 무시한다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Asset;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	bool Nanite = true;

	/** complex(렌더 메시 그대로) · box(단순 상자) · none(충돌 없음) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Collision = TEXT("complex");

	/** 재질 칸 이름 → 재질 경로. 임포트한 메시만 바꾼다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TMap<FString, FString> Materials;
};

/** 문·창 BP 의 부품 메시 컴포넌트 하나 */
USTRUCT(BlueprintType)
struct LEVELBUILDEREDITOR_API FOpeningPartDesc
{
	GENERATED_BODY()

	/** 컴포넌트 이름(= 명세의 ComponentName). 원래 배치 라벨의 끝(Left, Top_Right, Frame_Glass) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FName Name;

	/** 메시 이름(Meshes[].Name) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Mesh;

	/** 부모 부품 이름. 비면 루트 아래(유리는 본체 아래) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FName Parent;

	/** 부모 기준 상대 위치(cm)·회전 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FVector Location = FVector::ZeroVector;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FRotator Rotation = FRotator::ZeroRotator;

	/** 움직이는 부품과 그 유리는 Movable */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	bool Movable = false;
};

/** 문·창 BP 하나의 설명 */
USTRUCT(BlueprintType)
struct LEVELBUILDEREDITOR_API FOpeningBlueprintDesc
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FName BlueprintName;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	ELevelBuilderOpeningKind Kind = ELevelBuilderOpeningKind::Door;

	/** Actor 자식 클래스. 비면 설정(문·창 부모 클래스) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FSoftClassPath ParentClass;

	/** ActorComponent 자식 클래스. 비면 설정(구현 컴포넌트), 설정도 비면 붙이지 않는다(액터 방식 게임) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FSoftClassPath ComponentClass;

	/** 구현체에 넘길 명세. Id 는 BlueprintName 으로 채운다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FLevelBuilderOpeningSpec Spec;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FOpeningPartDesc> Parts;
};

/** 레벨에 놓는 액터 하나(Packed·Loose) */
USTRUCT(BlueprintType)
struct LEVELBUILDEREDITOR_API FLevelBuilderPlacement
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Label;

	/** 메시 이름. 비면 조명(Light) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Mesh;

	/** 조명 종류(rect). Mesh 가 비었을 때만 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Light;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	float LightLumens = 0.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	float LightWidthCm = 0.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	float LightHeightCm = 0.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	float LightRadiusCm = 900.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FVector Location = FVector::ZeroVector;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FRotator Rotation = FRotator::ZeroRotator;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Folder;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FName> Tags;

	/** Static · Movable */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Mobility = TEXT("Static");

	/** 붙을 액터 라벨(같은 묶음 안). 월드 변환을 유지한 채 붙인다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString AttachTo;
};

/** 문·창 BP 를 놓는 자리 하나 */
USTRUCT(BlueprintType)
struct LEVELBUILDEREDITOR_API FLevelBuilderOpeningPlacement
{
	GENERATED_BODY()

	/** 개구부 ID(D1). 라벨은 Label, 비면 Id */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FName Id;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Label;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FName BlueprintName;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FVector Location = FVector::ZeroVector;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FRotator Rotation = FRotator::ZeroRotator;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Folder;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FName> Tags;
};

/** 조립 명세 전체. 문·창만 양산할 때는 Meshes·Blueprints 만 채운다 */
USTRUCT(BlueprintType)
struct LEVELBUILDEREDITOR_API FLevelBuilderManifest
{
	GENERATED_BODY()

	static constexpr int32 CurrentSchemaVersion = 1;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	int32 SchemaVersion = CurrentSchemaVersion;

	/** 출력 루트(/Game/ 아래). Meshes·Blueprints·LevelInstances 가 이 아래 생긴다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Root;

	/** 레벨 이름에 쓰는 이름(LI_<AssetName>_Building) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString AssetName;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FLevelBuilderMeshDesc> Meshes;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FOpeningBlueprintDesc> Blueprints;

	/** 공간 레벨에 놓는 PLA 인스턴스의 라벨·폴더·태그 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString BuildingLabel = TEXT("Building");

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString BuildingFolder = TEXT("Structure");

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FName> BuildingTags;

	/** 고정 메시: 건물 원본 레벨 → Packed Level Actor */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FLevelBuilderPlacement> Packed;

	/** PLA 밖에 따로 두는 액터(조명, 토글 그룹) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FLevelBuilderPlacement> Loose;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FLevelBuilderOpeningPlacement> Openings;
};

/** 빌드 결과: 단계별 수와 경고·오류 문구 */
USTRUCT(BlueprintType)
struct LEVELBUILDEREDITOR_API FLevelBuilderResult
{
	GENERATED_BODY()

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "LevelBuilder")
	bool bSuccess = false;

	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "LevelBuilder")
	TMap<FName, int32> Counts;

	/** "error: …" · "warning: …" · "info: …" */
	UPROPERTY(VisibleAnywhere, BlueprintReadOnly, Category = "LevelBuilder")
	TArray<FString> Messages;

	void Error(const FString& Text);
	void Warning(const FString& Text);
	void Info(const FString& Text);
	bool HasErrors() const;
};

namespace LevelBuilderManifestIO
{
	/** JSON 문자열 → 명세. SchemaVersion 이 다르거나 형식이 틀리면 false 와 이유 */
	LEVELBUILDEREDITOR_API bool Parse(const FString& Json, FLevelBuilderManifest& Out, FString& OutError);

	/** 파일 → 명세 */
	LEVELBUILDEREDITOR_API bool Load(const FString& Path, FLevelBuilderManifest& Out, FString& OutError);

	/** 명세 → JSON(왕복 테스트·디버깅용) */
	LEVELBUILDEREDITOR_API FString ToJson(const FLevelBuilderManifest& Manifest);

	/**
	 * 로드 전 검증: Root 는 /Game/ 아래·.. 없음·올바른 패키지 경로, 메시 이름 유일, BP 이름 유일,
	 * 부품·배치가 가리키는 메시·BP 가 있는지. 문제를 모두 OutErrors 에 담는다
	 */
	LEVELBUILDEREDITOR_API bool Validate(const FLevelBuilderManifest& Manifest, TArray<FString>& OutErrors);

	/** BP 설명의 내용 지문(같은 이름에 다른 내용인지 가리는 데 쓴다) */
	LEVELBUILDEREDITOR_API FString Fingerprint(const FOpeningBlueprintDesc& Desc);
}
