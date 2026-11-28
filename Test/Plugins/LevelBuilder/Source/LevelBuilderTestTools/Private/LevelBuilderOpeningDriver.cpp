#include "LevelBuilderOpeningDriver.h"

#include "Engine/World.h"
#include "EngineUtils.h"
#include "LevelBuilderLog.h"
#include "LevelBuilderRuntimeLibrary.h"

const TCHAR* ALevelBuilderOpeningDriver::NoTargetMarker = TEXT("LEVELBUILDER_DRIVER_NO_TARGET");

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
	if (FMath::IsNearlyEqual(OpenAmount, LastSent))
	{
		return;
	}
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
