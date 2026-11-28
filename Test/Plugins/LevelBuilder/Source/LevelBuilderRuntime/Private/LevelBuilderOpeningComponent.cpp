#include "LevelBuilderOpeningComponent.h"

#include "Components/SceneComponent.h"
#include "Engine/World.h"
#include "GameFramework/Actor.h"
#include "LevelBuilderLog.h"
#include "LevelBuilderRuntimeLibrary.h"

namespace
{
	/** 원형이 BP·액터 템플릿이면 그 상대 변환, 아니면(실행 중에 붙인 컴포넌트) 지금 상대 변환 */
	FTransform ClosedTransformOf(const USceneComponent* Comp)
	{
		const USceneComponent* Arch = Cast<USceneComponent>(Comp->GetArchetype());
		if (Arch && Arch != Comp && !Arch->HasAnyFlags(RF_ClassDefaultObject))
		{
			return Arch->GetRelativeTransform();
		}
		return Comp->GetRelativeTransform();
	}
}

ULevelBuilderOpeningComponent::ULevelBuilderOpeningComponent()
{
	PrimaryComponentTick.bCanEverTick = true;
	PrimaryComponentTick.bStartWithTickEnabled = false;
}

float ULevelBuilderOpeningComponent::GetEffectiveOpenSpeed() const
{
	if (OpenSpeed > 0.f)
	{
		return OpenSpeed;
	}
	return Spec.Kind == ELevelBuilderOpeningKind::Window ? DefaultWindowSpeed : DefaultDoorSpeed;
}

void ULevelBuilderOpeningComponent::Open()
{
	Execute_SetOpenAmount(this, 1.f, false);
}

void ULevelBuilderOpeningComponent::Close()
{
	Execute_SetOpenAmount(this, 0.f, false);
}

void ULevelBuilderOpeningComponent::Toggle()
{
	const bool bOpenish = State == ELevelBuilderOpenState::Open || State == ELevelBuilderOpenState::Opening;
	if (bOpenish)
	{
		Close();
	}
	else
	{
		Open();
	}
}

void ULevelBuilderOpeningComponent::ApplyOpeningSpec_Implementation(const FLevelBuilderOpeningSpec& InSpec)
{
	Spec = InSpec;
	Parts.Reset();
	bPartsResolved = false;
}

FLevelBuilderOpeningSpec ULevelBuilderOpeningComponent::GetOpeningSpec_Implementation() const
{
	return Spec;
}

float ULevelBuilderOpeningComponent::GetOpenAmount_Implementation() const
{
	return Current;
}

void ULevelBuilderOpeningComponent::SetOpenAmount_Implementation(float Alpha, bool bInstant)
{
	Target = FMath::Clamp(Alpha, 0.f, 1.f);
	if (!bPartsResolved)
	{
		ResolveParts();
	}

	// 에디터 월드는 틱이 돌지 않으므로 보간 요청도 바로 적용한다
	const UWorld* World = GetWorld();
	const bool bCanTick = World && World->IsGameWorld();
	if (bInstant || !bCanTick || FMath::IsNearlyEqual(Current, Target))
	{
		Current = Target;
		ApplyPose();
		SetComponentTickEnabled(false);
		SetState(Current > 0.f ? ELevelBuilderOpenState::Open : ELevelBuilderOpenState::Closed);
		return;
	}
	SetState(Target > Current ? ELevelBuilderOpenState::Opening : ELevelBuilderOpenState::Closing);
	SetComponentTickEnabled(true);
}

void ULevelBuilderOpeningComponent::BeginPlay()
{
	Super::BeginPlay();
	ResolveParts();
	ApplyPose();
}

void ULevelBuilderOpeningComponent::TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction)
{
	Super::TickComponent(DeltaTime, TickType, ThisTickFunction);

	Current = FMath::FInterpConstantTo(Current, Target, DeltaTime, GetEffectiveOpenSpeed());
	if (FMath::IsNearlyEqual(Current, Target, KINDA_SMALL_NUMBER))
	{
		Current = Target;
	}
	ApplyPose();
	if (Current == Target)
	{
		SetComponentTickEnabled(false);
		SetState(Current > 0.f ? ELevelBuilderOpenState::Open : ELevelBuilderOpenState::Closed);
	}
}

void ULevelBuilderOpeningComponent::ResolveParts()
{
	Parts.Reset();
	bPartsResolved = true;
	AActor* Owner = GetOwner();
	if (!Owner)
	{
		return;
	}
	for (const FLevelBuilderPartSpec& Part : Spec.Parts)
	{
		if (Part.Motion.Type == ELevelBuilderMotionType::None)
		{
			continue;
		}
		USceneComponent* Comp = ULevelBuilderRuntimeLibrary::FindPartComponent(Owner, Part.ComponentName);
		if (!Comp)
		{
			UE_LOG(LogLevelBuilder, Warning, TEXT("%s: part component '%s' not found, skipped"), *Owner->GetName(),
				*Part.ComponentName.ToString());
			continue;
		}
		Parts.Add({Comp, ClosedTransformOf(Comp), Part.Motion});
	}
}

void ULevelBuilderOpeningComponent::ApplyPose()
{
	for (const FResolvedPart& Part : Parts)
	{
		USceneComponent* Comp = Part.Component.Get();
		if (!Comp)
		{
			continue;
		}
		const FTransform Want = Part.Motion.Evaluate(Part.Closed, Current);
		if (!Comp->GetRelativeTransform().Equals(Want, 1e-3))
		{
			Comp->SetRelativeTransform(Want);
		}
	}
}

void ULevelBuilderOpeningComponent::SetState(ELevelBuilderOpenState NewState)
{
	if (State == NewState)
	{
		return;
	}
	State = NewState;
	OnOpenStateChanged.Broadcast(NewState);
}
