// 문·창 계약: 게임 코드와 LevelBuilder 가 함께 보는 헤더는 이것 하나다.
// 명세 구조체는 인터페이스 함수의 인자 타입이라 같은 계약의 일부다.
// 개발 단계: Version 은 1 고정, 바뀐 내용은 플러그인 README 계약 절에 날짜와 함께 적는다.

#pragma once

#include "CoreMinimal.h"
#include "UObject/Interface.h"
#include "LevelBuilderOpeningContract.generated.h"

/** 개구부 종류 */
UENUM(BlueprintType)
enum class ELevelBuilderOpeningKind : uint8
{
	Door,
	Window
};

/** 부품의 역할. 동작 계산에는 쓰지 않고, 검사·게임 쪽 표시용이다(Panel = 문짝·창짝) */
UENUM(BlueprintType)
enum class ELevelBuilderPartRole : uint8
{
	Frame,
	Panel,
	Glass
};

/** 부품이 열릴 때 움직이는 방식 */
UENUM(BlueprintType)
enum class ELevelBuilderMotionType : uint8
{
	/** 움직이지 않는다(틀·고정 유리) */
	None,
	/** 부품 원점(경첩)을 지나는 부품 로컬 축으로 돈다 */
	Rotate,
	/** 부품 로컬 방향으로 미끄러진다 */
	Slide
};

/**
 * 부품 하나의 열림 동작. 닫힌 상대 변환에 Alpha(0 닫힘 ~ 1 열림)만큼 더한다.
 * 회전은 부품 로컬 축(원점=경첩) 기준이고 각도의 부호가 방향이다. 열린 회전 = 닫힌 회전 * FQuat(Axis, 각도 × Alpha).
 * 예: FRotator 의 yaw +θ 는 Axis (0,0,1)·각도 +θ, roll +θ 는 Axis (1,0,0)·각도 −θ 와 같다.
 */
USTRUCT(BlueprintType)
struct LEVELBUILDERRUNTIME_API FLevelBuilderMotion
{
	GENERATED_BODY()

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	ELevelBuilderMotionType Type = ELevelBuilderMotionType::None;

	/** Rotate 의 회전축(부품 로컬). 길이는 상관없고 0 이면 움직이지 않는다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FVector Axis = FVector::UpVector;

	/** Rotate 의 열린 각도(도). FQuat(Axis, 각도) 그대로 쓴다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	float OpenAngleDeg = 0.f;

	/** Slide 의 열린 이동(cm, 부품 로컬) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FVector OpenOffsetCm = FVector::ZeroVector;

	/**
	 * 닫힌 상대 변환과 열린 정도로 그 순간의 상대 변환을 계산한다(순수 계산).
	 * Alpha 는 0~1 로 잘라 쓴다. 비율(scale)은 닫힌 값 그대로다.
	 */
	FTransform Evaluate(const FTransform& Closed, float Alpha) const;

	bool operator==(const FLevelBuilderMotion& Other) const;
};

/** 문·창 부품 하나: 이름으로 액터의 컴포넌트를 찾는다 */
USTRUCT(BlueprintType)
struct LEVELBUILDERRUNTIME_API FLevelBuilderPartSpec
{
	GENERATED_BODY()

	/** 액터의 SceneComponent 이름(블루프린트 SCS 변수 이름) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FName ComponentName;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	ELevelBuilderPartRole Role = ELevelBuilderPartRole::Frame;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FLevelBuilderMotion Motion;

	bool operator==(const FLevelBuilderPartSpec& Other) const;
};

/** 문·창 명세. 빌더가 BP 기본값에 한 번 넣고, 구현체가 저장한다 */
USTRUCT(BlueprintType)
struct LEVELBUILDERRUNTIME_API FLevelBuilderOpeningSpec
{
	GENERATED_BODY()

	static constexpr int32 CurrentVersion = 1;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	int32 Version = CurrentVersion;

	/** BP 유형 이름(BlueprintName). 같은 BP 를 쓰는 개구부들은 같은 값이고, 개구부 하나하나는 액터 태그로 가른다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FName Id;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	ELevelBuilderOpeningKind Kind = ELevelBuilderOpeningKind::Door;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FLevelBuilderPartSpec> Parts;

	bool operator==(const FLevelBuilderOpeningSpec& Other) const;
};

UINTERFACE(MinimalAPI, Blueprintable)
class ULevelBuilderOpening : public UInterface
{
	GENERATED_BODY()
};

/**
 * 여닫는 문·창의 계약. 액터가 구현해도, 액터의 컴포넌트가 구현해도 된다.
 * 부르는 쪽은 직접 부르지 않고 ILevelBuilderOpening::Execute_* 를 쓴다(블루프린트 구현체는 Cast 가 nullptr 이다).
 * 액터만 알 때는 ULevelBuilderRuntimeLibrary::SetActorOpenAmount 가 구현체를 찾아 부른다.
 *
 * 실패 방식(모든 함수 공통): 명세의 부품을 액터에서 찾지 못하면 경고 로그만 남기고 그 부품을 건너뛴다. 크래시하지 않는다.
 *
 * 열린 정도는 움직이는 부품(명세 Parts 중 Motion.Type 이 None 아닌 것)마다 따로 있다.
 * - 부품 상태는 명세를 받는 순간부터 있다(모두 0). 부품 컴포넌트를 찾기 전·스폰 직후·에디터 월드에서도 Get 은 0 이다.
 * - SetOpenAmount 는 모든 움직이는 부품을 같은 값으로, SetPartOpenAmount 는 그 부품만 바꾼다.
 * - GetOpenAmount 는 움직이는 부품 열린 정도의 최댓값(움직이는 부품이 없으면 0).
 * (2026-11-29 부품별 여닫기 추가. 명세 구조체 Version 은 그대로 1)
 */
class LEVELBUILDERRUNTIME_API ILevelBuilderOpening
{
	GENERATED_BODY()

public:
	/**
	 * 빌드 때 BP 기본값(생성 클래스 CDO 나 컴포넌트 템플릿)에서 한 번 불린다.
	 * 저장 책임: 구현체가 자기 UPROPERTY 에 저장해 BP 를 컴파일·저장한 뒤에도 남게 한다.
	 */
	UFUNCTION(BlueprintCallable, BlueprintNativeEvent, Category = "LevelBuilder")
	void ApplyOpeningSpec(const FLevelBuilderOpeningSpec& Spec);

	/** 저장한 명세. 검사·도구가 구현을 몰라도 기대 자세를 계산할 수 있게 한다 */
	UFUNCTION(BlueprintCallable, BlueprintNativeEvent, Category = "LevelBuilder")
	FLevelBuilderOpeningSpec GetOpeningSpec() const;

	/**
	 * 모든 움직이는 부품을 같은 값으로 연다. Alpha 0 은 닫힘, 1 은 열림이고 범위 밖 값은 잘라 쓴다.
	 * bInstant 면 그 자리로 바로 가고, 아니면 구현 방식대로(보간·애니메이션) 움직인다.
	 * 에디터 월드(BeginPlay 전)에서 불려도 bInstant 는 바로 적용돼야 한다(검사·촬영이 쓴다).
	 */
	UFUNCTION(BlueprintCallable, BlueprintNativeEvent, Category = "LevelBuilder")
	void SetOpenAmount(float Alpha, bool bInstant);

	/** 움직이는 부품 열린 정도의 최댓값(0~1). 움직이는 부품이 없으면 0 */
	UFUNCTION(BlueprintCallable, BlueprintNativeEvent, Category = "LevelBuilder")
	float GetOpenAmount() const;

	/**
	 * 부품 하나만 연다(ComponentName 은 명세 Parts 의 이름). Alpha·bInstant 는 SetOpenAmount 와 같고 다른 부품은 그대로 둔다.
	 * - 명세에 없는 이름: 경고 로그 후 무시
	 * - 움직이지 않는 부품(Motion.Type None, 예: Frame·Glass): 경고 로그 후 무시
	 */
	UFUNCTION(BlueprintCallable, BlueprintNativeEvent, Category = "LevelBuilder")
	void SetPartOpenAmount(FName ComponentName, float Alpha, bool bInstant);

	/**
	 * 부품 하나의 열린 정도(0~1).
	 * - 명세에 없는 이름: -1
	 * - 움직이지 않는 부품: 0
	 * - 아직 Set 을 부르지 않은 움직이는 부품(스폰 직후·에디터 월드 포함): 0
	 */
	UFUNCTION(BlueprintCallable, BlueprintNativeEvent, Category = "LevelBuilder")
	float GetPartOpenAmount(FName ComponentName) const;
};
