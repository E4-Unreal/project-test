#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "LevelBuilderOpeningDriver.generated.h"

/** 구동 액터가 남기는 부품 자세 사건 하나(실행기가 로그 표지로 읽어 판정) */
struct FLevelBuilderDriverPoseEvent
{
	/** open(값이 1 에 닿은 첫 틱)·return(그 뒤 값이 0 에 닿은 첫 틱)·missing(부품 컴포넌트 없음) */
	FString Event;
	/** 주기 번호(1 부터) */
	int32 Cycle = 0;
	FName Part;
	/** 기준(닫힌 자세) 대비 상대 위치 거리(cm) */
	double DLocCm = 0.0;
	/** 기준 대비 상대 회전 각(도) */
	double DRotDeg = 0.0;
};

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
 * - 자세 사건: 값이 0(허용 오차 PoseEps) 인 틱에 움직이는 부품(명세 Motion 이 None 아님)의 상대 변환을 기준으로 잡고,
 *   값이 1 에 닿은 첫 틱에 open, 그 뒤 0 에 닿은 첫 틱에 return 사건을 부품마다 남긴다(주기마다 반복).
 *   열린 값일 때 늦게 찾은 대상은 기준을 잡지 않는다(열린 자세를 기준으로 삼지 않음). 컴포넌트가 없는 부품은 missing.
 *   고정 표지 로그 `LEVELBUILDER_DRIVER_POSE event=<open|return|missing> cycle=<n> tag=<태그> part=<이름> dloc_cm=<f> drot_deg=<f>`
 *   를 남긴다(실행기가 녹화 로그에서 읽는다). 화소가 아니라 자세라 PC·품질 설정과 무관하다.
 */
UCLASS(Blueprintable, NotPlaceable)
class LEVELBUILDERTESTTOOLS_API ALevelBuilderOpeningDriver : public AActor
{
	GENERATED_BODY()

public:
	ALevelBuilderOpeningDriver();

	static const TCHAR* NoTargetMarker;
	static const TCHAR* PoseMarker;
	/** 값이 0·1 에 닿았다고 보는 허용 오차 */
	static constexpr float PoseEps = 1e-3f;

	/** 시퀀서가 움직이는 열린 정도(0~1) */
	UPROPERTY(Interp, EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder|Test")
	float OpenAmount = 0.f;

	/** 대상 액터 태그(예: Space.Elem:D1) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder|Test")
	FName TargetTag;

	/** 열 부품(명세 Parts 의 이름, 예: Left). 비면 개구부 전체 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder|Test")
	FName TargetPart;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder|Test")
	float FindTimeoutSeconds = 3.f;

	/** 찾은 대상 수 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder|Test")
	int32 GetTargetCount() const { return Targets.Num(); }

	/** 지금까지 남긴 자세 사건(테스트용 조회) */
	const TArray<FLevelBuilderDriverPoseEvent>& GetPoseEvents() const { return PoseEvents; }

	virtual void Tick(float DeltaSeconds) override;
	virtual bool ShouldTickIfViewportsOnly() const override { return true; }

protected:
	virtual void BeginPlay() override;

private:
	enum class EPoseState : uint8
	{
		NoBaseline,
		WaitOpen,
		WaitReturn
	};

	void FindTargets();
	/** 값이 0·1 에 닿은 틱에 기준 잡기·사건 남기기 */
	void UpdatePose();
	void AddPoseEvent(const TCHAR* Event, FName Part, double DLocCm, double DRotDeg);
	void ReportPoses(const TCHAR* Event);

	TArray<TWeakObjectPtr<AActor>> Targets;
	float LastSent = -1.f;
	float SinceStart = 0.f;
	bool bReportedNoTarget = false;

	EPoseState PoseState = EPoseState::NoBaseline;
	int32 PoseCycle = 1;
	/** 기준을 잡은 부품: 컴포넌트 → (부품 이름, 닫힌 상대 변환) */
	TArray<TPair<TWeakObjectPtr<USceneComponent>, TPair<FName, FTransform>>> Baselines;
	TArray<FLevelBuilderDriverPoseEvent> PoseEvents;
};
