#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "LevelBuilderOpeningContract.h"
#include "LevelBuilderTestDoubleOpening.generated.h"

/**
 * 테스트 대역: 액터가 직접 계약을 구현한 경우. 받은 호출을 기록하고, 부품은 명세 동작대로 바로 옮긴다.
 * 도우미·구동 액터·계약 검사가 구현을 모르고 계약만으로 부르는지 확인하는 데 쓴다. 출시 빌드에는 없다(DeveloperTool).
 */
UCLASS(NotPlaceable, Transient)
class LEVELBUILDERTESTTOOLS_API ALevelBuilderTestDoubleOpening : public AActor, public ILevelBuilderOpening
{
	GENERATED_BODY()

public:
	ALevelBuilderTestDoubleOpening();

	UPROPERTY(VisibleAnywhere, Category = "LevelBuilder|Test")
	FLevelBuilderOpeningSpec LastSpec;

	UPROPERTY(VisibleAnywhere, Category = "LevelBuilder|Test")
	float LastAlpha = -1.f;

	UPROPERTY(VisibleAnywhere, Category = "LevelBuilder|Test")
	bool bLastInstant = false;

	UPROPERTY(VisibleAnywhere, Category = "LevelBuilder|Test")
	int32 SetCount = 0;

	virtual void ApplyOpeningSpec_Implementation(const FLevelBuilderOpeningSpec& Spec) override;
	virtual FLevelBuilderOpeningSpec GetOpeningSpec_Implementation() const override;
	virtual void SetOpenAmount_Implementation(float Alpha, bool bInstant) override;
	virtual float GetOpenAmount_Implementation() const override;

private:
	/** 부품 이름 → 처음 본 상대 변환(닫힘) */
	TMap<FName, FTransform> ClosedByName;
	float Current = 0.f;
};
