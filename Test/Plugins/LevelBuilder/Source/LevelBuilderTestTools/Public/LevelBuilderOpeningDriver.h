#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "LevelBuilderOpeningDriver.generated.h"

/**
 * 여닫이 테스트 시퀀스의 구동 액터(테스트 전용). 시퀀서가 OpenAmount 를 키로 움직이면, 값이 바뀐 틱마다
 * TargetTag 를 단 액터에 계약으로(즉시) 전한다. 시간 흐름은 시퀀서가 정한다.
 * TargetPart 가 비면 개구부 전체(SetActorOpenAmount), 있으면 그 부품만(SetActorPartOpenAmount) 연다.
 *
 * - 대상은 태그로 찾는다(액터 참조를 저장하지 않음: Level Instance 경계를 넘는 참조는 실행 중에 풀리지 않는다).
 *   Level Instance 는 게임 월드에서 늦게 붙으므로 못 찾으면 틱마다 다시 찾는다.
 * - FindTimeoutSeconds 안에 못 찾으면 고정 표지 `LEVELBUILDER_DRIVER_NO_TARGET tag=<태그>` 를 경고 로그로 한 번 남긴다
 *   (테스트 실행기가 자식 프로세스 로그에서 읽어 "대상 없음"으로 적는다). 그 뒤에도 계속 찾는다.
 * - 시퀀스가 Spawnable 로 만들고 템플릿에 TargetTag 를 준다.
 */
UCLASS(Blueprintable, NotPlaceable)
class LEVELBUILDERTESTTOOLS_API ALevelBuilderOpeningDriver : public AActor
{
	GENERATED_BODY()

public:
	ALevelBuilderOpeningDriver();

	static const TCHAR* NoTargetMarker;

	/** 시퀀서가 움직이는 열린 정도(0~1) */
	UPROPERTY(Interp, EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder|Test")
	float OpenAmount = 0.f;

	/** 대상 액터 태그(예: Space.Elem:D1) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder|Test")
	FName TargetTag;

	/** 열 부품(명세 Parts 의 이름, 예: LeafL). 비면 개구부 전체 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder|Test")
	FName TargetPart;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder|Test")
	float FindTimeoutSeconds = 3.f;

	/** 찾은 대상 수 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder|Test")
	int32 GetTargetCount() const { return Targets.Num(); }

	virtual void Tick(float DeltaSeconds) override;
	virtual bool ShouldTickIfViewportsOnly() const override { return true; }

protected:
	virtual void BeginPlay() override;

private:
	void FindTargets();

	TArray<TWeakObjectPtr<AActor>> Targets;
	float LastSent = -1.f;
	float SinceStart = 0.f;
	bool bReportedNoTarget = false;
};
