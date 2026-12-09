#pragma once

#include "CoreMinimal.h"
#include "Components/ActorComponent.h"
#include "LevelBuilderOpeningContract.h"
#include "LevelBuilderOpeningComponent.generated.h"

class USceneComponent;

UENUM(BlueprintType)
enum class ELevelBuilderOpenState : uint8
{
	Closed,
	Opening,
	Open,
	Closing
};

DECLARE_DYNAMIC_MULTICAST_DELEGATE_OneParam(FLevelBuilderOpenStateChanged, ELevelBuilderOpenState, NewState);

/**
 * 계약의 기본 구현. 문·창 BP 에 붙이면 명세의 부품 컴포넌트를 이름으로 찾아 열고 닫는다.
 * 입력·상호작용 트리거는 없다(게임이 Open·Close·Toggle 이나 계약 함수를 부른다). 움직이는 동안에만 틱한다.
 * 움직이는 부품마다 열린 정도(Current·Target)를 따로 둔다(SetPartOpenAmount). 전체 상태는 부품 상태에서 계산한다:
 * Target > Current 인 부품이 있으면 Opening, 아니고 Target < Current 인 부품이 있으면 Closing,
 * 모두 도달했으면 최댓값 > 0 이면 Open, 아니면 Closed.
 *
 * 닫힌 자세: 부품 컴포넌트의 원형(archetype)이 BP 템플릿이면 그 상대 변환이 닫힌 자세다. 그래서 열린 채 저장된 레벨도
 * 닫힘을 바르게 안다. 원형이 없는(실행 중에 붙인) 컴포넌트는 처음 찾을 때의 상대 변환을 닫힌 자세로 기억한다.
 */
UCLASS(ClassGroup = (LevelBuilder), meta = (BlueprintSpawnableComponent))
class LEVELBUILDERRUNTIME_API ULevelBuilderOpeningComponent : public UActorComponent, public ILevelBuilderOpening
{
	GENERATED_BODY()

public:
	ULevelBuilderOpeningComponent();

	static constexpr float DefaultDoorSpeed = 1.0f;
	static constexpr float DefaultWindowSpeed = 0.6f;

	/** 빌더가 넣은 명세(ApplyOpeningSpec 로 바뀜) */
	UPROPERTY(EditAnywhere, BlueprintReadOnly, Category = "LevelBuilder")
	FLevelBuilderOpeningSpec Spec;

	/** 초당 Alpha 변화량. 0 이하면 종류별 기본값(문 1.0, 창 0.6) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	float OpenSpeed = 0.f;

	UPROPERTY(BlueprintAssignable, Category = "LevelBuilder")
	FLevelBuilderOpenStateChanged OnOpenStateChanged;

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	void Open();

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	void Close();

	/** 열렸거나 여는 중이면 닫고, 아니면 연다 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	void Toggle();

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	ELevelBuilderOpenState GetOpenState() const { return State; }

	/** 실제로 쓰는 속도(OpenSpeed 또는 종류별 기본값) */
	float GetEffectiveOpenSpeed() const;

	// ILevelBuilderOpening
	virtual void ApplyOpeningSpec_Implementation(const FLevelBuilderOpeningSpec& InSpec) override;
	virtual FLevelBuilderOpeningSpec GetOpeningSpec_Implementation() const override;
	virtual void SetOpenAmount_Implementation(float Alpha, bool bInstant) override;
	virtual float GetOpenAmount_Implementation() const override;
	virtual void SetPartOpenAmount_Implementation(FName ComponentName, float Alpha, bool bInstant) override;
	virtual float GetPartOpenAmount_Implementation(FName ComponentName) const override;

	virtual void TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction) override;

#if WITH_EDITOR
	virtual void PostEditChangeProperty(FPropertyChangedEvent& PropertyChangedEvent) override;
#endif

protected:
	virtual void BeginPlay() override;

private:
	/** 움직이는 부품 하나의 상태. Component·Closed 는 처음 적용 때 찾는다 */
	struct FPartState
	{
		FName Name;
		FLevelBuilderMotion Motion;
		float Current = 0.f;
		float Target = 0.f;
		TWeakObjectPtr<USceneComponent> Component;
		FTransform Closed;
	};

	/**
	 * 명세의 움직이는 부품마다 상태를 만든다. 같은 이름의 이전 상태는 열린 정도를 이어받는다.
	 * 저장된 BP 를 스폰하면 명세(UPROPERTY)만 복사되고 ApplyOpeningSpec 이 다시 불리지 않으므로 처음 쓸 때도 부른다.
	 */
	void BuildPartStates();
	void EnsurePartStates();
	/** 부품 컴포넌트를 찾아 닫힌 자세와 함께 기억한다. 없는 이름은 경고 후 건너뛴다 */
	void ResolveParts();
	/** Only 가 None 이면 모든 움직이는 부품, 아니면 그 부품만 목표를 바꾼다 */
	void MoveParts(FName Only, float Alpha, bool bInstant);
	void ApplyPose();
	/** 아직 목표에 못 간 부품이 있을 때만 틱하고, 전체 상태를 다시 계산한다 */
	void RefreshTickAndState();
	ELevelBuilderOpenState ComputeState() const;
	void SetState(ELevelBuilderOpenState NewState);
	const FPartState* FindState(FName Name) const;
	const FLevelBuilderPartSpec* FindSpecPart(FName Name) const;

	TArray<FPartState> PartStates;
	bool bStatesBuilt = false;
	bool bPartsResolved = false;
	ELevelBuilderOpenState State = ELevelBuilderOpenState::Closed;
};
