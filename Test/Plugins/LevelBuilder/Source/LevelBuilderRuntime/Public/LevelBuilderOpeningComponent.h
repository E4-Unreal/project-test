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

	virtual void TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction) override;

protected:
	virtual void BeginPlay() override;

private:
	struct FResolvedPart
	{
		TWeakObjectPtr<USceneComponent> Component;
		FTransform Closed;
		FLevelBuilderMotion Motion;
	};

	/** 명세의 움직이는 부품을 찾아 닫힌 자세와 함께 기억한다. 없는 이름은 경고 후 건너뛴다 */
	void ResolveParts();
	void ApplyPose();
	void SetState(ELevelBuilderOpenState NewState);

	TArray<FResolvedPart> Parts;
	bool bPartsResolved = false;
	float Current = 0.f;
	float Target = 0.f;
	ELevelBuilderOpenState State = ELevelBuilderOpenState::Closed;
};
