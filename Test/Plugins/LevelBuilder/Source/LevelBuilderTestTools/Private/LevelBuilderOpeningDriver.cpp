#include "LevelBuilderOpeningDriver.h"

#include "Engine/World.h"
#include "EngineUtils.h"
#include "LevelBuilderLog.h"
#include "LevelBuilderOpeningContract.h"
#include "LevelBuilderRuntimeLibrary.h"

const TCHAR* ALevelBuilderOpeningDriver::NoTargetMarker = TEXT("LEVELBUILDER_DRIVER_NO_TARGET");
const TCHAR* ALevelBuilderOpeningDriver::PoseMarker = TEXT("LEVELBUILDER_DRIVER_POSE");

ALevelBuilderOpeningDriver::ALevelBuilderOpeningDriver()
{
	PrimaryActorTick.bCanEverTick = true;
	PrimaryActorTick.bStartWithTickEnabled = true;
	RootComponent = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
}

void ALevelBuilderOpeningDriver::BeginPlay()
{
	Super::BeginPlay();
	LastSent = -1.f;
	SinceStart = 0.f;
	bReportedNoTarget = false;
	PoseState = EPoseState::NoBaseline;
	PoseCycle = 1;
	Baselines.Reset();
	PoseEvents.Reset();
	FindTargets();
}

void ALevelBuilderOpeningDriver::FindTargets()
{
	Targets.Reset();
	if (TargetTag.IsNone() || !GetWorld())
	{
		return;
	}
	for (TActorIterator<AActor> It(GetWorld()); It; ++It)
	{
		if (*It != this && It->ActorHasTag(TargetTag))
		{
			Targets.Add(*It);
		}
	}
	if (!Targets.IsEmpty())
	{
		LastSent = -1.f; // 새로 찾은 대상에 지금 값을 다시 보낸다
	}
}

void ALevelBuilderOpeningDriver::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	SinceStart += DeltaSeconds;
	Targets.RemoveAll([](const TWeakObjectPtr<AActor>& T) { return !T.IsValid(); });
	if (Targets.IsEmpty())
	{
		FindTargets();
		if (Targets.IsEmpty())
		{
			if (!bReportedNoTarget && SinceStart >= FindTimeoutSeconds)
			{
				bReportedNoTarget = true;
				UE_LOG(LogLevelBuilder, Warning, TEXT("%s tag=%s"), NoTargetMarker, *TargetTag.ToString());
			}
			return;
		}
	}
	if (!FMath::IsNearlyEqual(OpenAmount, LastSent))
	{
		for (const TWeakObjectPtr<AActor>& Target : Targets)
		{
			if (TargetPart.IsNone())
			{
				ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Target.Get(), OpenAmount, true);
			}
			else
			{
				ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Target.Get(), TargetPart, OpenAmount, true);
			}
		}
		LastSent = OpenAmount;
	}
	UpdatePose(); // 즉시 전했으므로 이 틱의 자세가 이 값의 자세다
}

void ALevelBuilderOpeningDriver::AddPoseEvent(const TCHAR* Event, FName Part, double DLocCm, double DRotDeg)
{
	FLevelBuilderDriverPoseEvent& E = PoseEvents.AddDefaulted_GetRef();
	E.Event = Event;
	E.Cycle = PoseCycle;
	E.Part = Part;
	E.DLocCm = DLocCm;
	E.DRotDeg = DRotDeg;
	UE_LOG(LogLevelBuilder, Display, TEXT("%s event=%s cycle=%d tag=%s part=%s dloc_cm=%.4f drot_deg=%.4f"), PoseMarker, Event, PoseCycle,
		*TargetTag.ToString(), *Part.ToString(), DLocCm, DRotDeg);
}

void ALevelBuilderOpeningDriver::ReportPoses(const TCHAR* Event)
{
	for (const auto& B : Baselines)
	{
		const USceneComponent* C = B.Key.Get();
		if (!C)
		{
			AddPoseEvent(TEXT("missing"), B.Value.Key, 0.0, 0.0);
			continue;
		}
		const FTransform& Base = B.Value.Value;
		const FTransform Cur = C->GetRelativeTransform();
		const double DLoc = FVector::Dist(Base.GetLocation(), Cur.GetLocation());
		const double DRot = FMath::RadiansToDegrees(Base.GetRotation().AngularDistance(Cur.GetRotation()));
		AddPoseEvent(Event, B.Value.Key, DLoc, DRot);
	}
}

void ALevelBuilderOpeningDriver::UpdatePose()
{
	const float Eps = PoseEps;
	switch (PoseState)
	{
	case EPoseState::NoBaseline:
		if (OpenAmount > Eps)
		{
			return; // 열린 자세를 기준으로 삼지 않는다
		}
		Baselines.Reset();
		for (const TWeakObjectPtr<AActor>& Target : Targets)
		{
			FLevelBuilderOpeningSpec Spec;
			if (!ULevelBuilderRuntimeLibrary::GetActorOpeningSpec(Target.Get(), Spec))
			{
				continue;
			}
			for (const FLevelBuilderPartSpec& Part : Spec.Parts)
			{
				if (Part.Motion.Type == ELevelBuilderMotionType::None)
				{
					continue;
				}
				USceneComponent* C = ULevelBuilderRuntimeLibrary::FindPartComponent(Target.Get(), Part.ComponentName);
				if (!C)
				{
					AddPoseEvent(TEXT("missing"), Part.ComponentName, 0.0, 0.0);
					continue;
				}
				Baselines.Emplace(TWeakObjectPtr<USceneComponent>(C), TPair<FName, FTransform>(Part.ComponentName, C->GetRelativeTransform()));
			}
		}
		PoseState = EPoseState::WaitOpen;
		return;
	case EPoseState::WaitOpen:
		if (OpenAmount >= 1.f - Eps)
		{
			ReportPoses(TEXT("open"));
			PoseState = EPoseState::WaitReturn;
		}
		return;
	case EPoseState::WaitReturn:
		if (OpenAmount <= Eps)
		{
			ReportPoses(TEXT("return"));
			++PoseCycle;
			PoseState = EPoseState::WaitOpen;
		}
		return;
	}
}
