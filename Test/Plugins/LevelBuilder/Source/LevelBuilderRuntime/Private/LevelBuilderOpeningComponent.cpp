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
	BuildPartStates();
}

FLevelBuilderOpeningSpec ULevelBuilderOpeningComponent::GetOpeningSpec_Implementation() const
{
	return Spec;
}

float ULevelBuilderOpeningComponent::GetOpenAmount_Implementation() const
{
	float Max = 0.f;
	for (const FPartState& Part : PartStates)
	{
		Max = FMath::Max(Max, Part.Current);
	}
	return Max;
}

void ULevelBuilderOpeningComponent::SetOpenAmount_Implementation(float Alpha, bool bInstant)
{
	MoveParts(NAME_None, Alpha, bInstant);
}

void ULevelBuilderOpeningComponent::SetPartOpenAmount_Implementation(FName ComponentName, float Alpha, bool bInstant)
{
	const FLevelBuilderPartSpec* Part = FindSpecPart(ComponentName);
	if (!Part)
	{
		UE_LOG(LogLevelBuilder, Warning, TEXT("%s: part '%s' not in spec, ignored"), *GetNameSafe(GetOwner()),
			*ComponentName.ToString());
		return;
	}
	if (Part->Motion.Type == ELevelBuilderMotionType::None)
	{
		UE_LOG(LogLevelBuilder, Warning, TEXT("%s: part '%s' does not move, ignored"), *GetNameSafe(GetOwner()),
			*ComponentName.ToString());
		return;
	}
	MoveParts(ComponentName, Alpha, bInstant);
}

float ULevelBuilderOpeningComponent::GetPartOpenAmount_Implementation(FName ComponentName) const
{
	if (const FPartState* Part = FindState(ComponentName))
	{
		return Part->Current;
	}
	// 상태를 아직 만들지 않았거나(저장된 BP 스폰 직후) 움직이지 않는 부품: 명세에 있으면 0
	return FindSpecPart(ComponentName) ? 0.f : -1.f;
}

void ULevelBuilderOpeningComponent::MoveParts(FName Only, float Alpha, bool bInstant)
{
	EnsurePartStates();
	if (!bPartsResolved)
	{
		ResolveParts();
	}

	// 에디터 월드는 틱이 돌지 않으므로 보간 요청도 바로 적용한다
	const UWorld* World = GetWorld();
	const bool bCanTick = World && World->IsGameWorld();
	const float Target = FMath::Clamp(Alpha, 0.f, 1.f);
	for (FPartState& Part : PartStates)
	{
		if (!Only.IsNone() && Part.Name != Only)
		{
			continue;
		}
		Part.Target = Target;
		if (bInstant || !bCanTick || FMath::IsNearlyEqual(Part.Current, Part.Target))
		{
			Part.Current = Part.Target;
		}
	}
	ApplyPose();
	RefreshTickAndState();
}

void ULevelBuilderOpeningComponent::BeginPlay()
{
	Super::BeginPlay();
	EnsurePartStates();
	ResolveParts();
	ApplyPose();
}

void ULevelBuilderOpeningComponent::TickComponent(float DeltaTime, ELevelTick TickType, FActorComponentTickFunction* ThisTickFunction)
{
	Super::TickComponent(DeltaTime, TickType, ThisTickFunction);

	const float Speed = GetEffectiveOpenSpeed();
	for (FPartState& Part : PartStates)
	{
		if (Part.Current == Part.Target)
		{
			continue;
		}
		Part.Current = FMath::FInterpConstantTo(Part.Current, Part.Target, DeltaTime, Speed);
		if (FMath::IsNearlyEqual(Part.Current, Part.Target, KINDA_SMALL_NUMBER))
		{
			Part.Current = Part.Target;
		}
	}
	ApplyPose();
	RefreshTickAndState();
}

#if WITH_EDITOR
void ULevelBuilderOpeningComponent::PostEditChangeProperty(FPropertyChangedEvent& PropertyChangedEvent)
{
	Super::PostEditChangeProperty(PropertyChangedEvent);
	if (PropertyChangedEvent.GetMemberPropertyName() == GET_MEMBER_NAME_CHECKED(ULevelBuilderOpeningComponent, Spec))
	{
		BuildPartStates();
	}
}
#endif

void ULevelBuilderOpeningComponent::BuildPartStates()
{
	TArray<FPartState> Old = MoveTemp(PartStates);
	PartStates.Reset();
	for (const FLevelBuilderPartSpec& Part : Spec.Parts)
	{
		// 같은 이름이 두 번 있으면 처음 것만 쓴다(FindSpecPart 와 같은 규칙)
		if (Part.Motion.Type == ELevelBuilderMotionType::None || FindState(Part.ComponentName))
		{
			continue;
		}
		FPartState& New = PartStates.AddDefaulted_GetRef();
		New.Name = Part.ComponentName;
		New.Motion = Part.Motion;
		if (const FPartState* Prev = Old.FindByPredicate([&Part](const FPartState& S) { return S.Name == Part.ComponentName; }))
		{
			New.Current = Prev->Current;
			New.Target = Prev->Target;
		}
	}
	bStatesBuilt = true;
	bPartsResolved = false;
}

void ULevelBuilderOpeningComponent::EnsurePartStates()
{
	if (!bStatesBuilt)
	{
		BuildPartStates();
	}
}

void ULevelBuilderOpeningComponent::ResolveParts()
{
	bPartsResolved = true;
	AActor* Owner = GetOwner();
	for (FPartState& Part : PartStates)
	{
		Part.Component = nullptr;
		if (!Owner)
		{
			continue;
		}
		USceneComponent* Comp = ULevelBuilderRuntimeLibrary::FindPartComponent(Owner, Part.Name);
		if (!Comp)
		{
			UE_LOG(LogLevelBuilder, Warning, TEXT("%s: part component '%s' not found, skipped"), *Owner->GetName(),
				*Part.Name.ToString());
			continue;
		}
		Part.Component = Comp;
		Part.Closed = ClosedTransformOf(Comp);
	}
}

void ULevelBuilderOpeningComponent::ApplyPose()
{
	for (const FPartState& Part : PartStates)
	{
		USceneComponent* Comp = Part.Component.Get();
		if (!Comp)
		{
			continue;
		}
		const FTransform Want = Part.Motion.Evaluate(Part.Closed, Part.Current);
		if (!Comp->GetRelativeTransform().Equals(Want, 1e-3))
		{
			Comp->SetRelativeTransform(Want);
		}
	}
}

void ULevelBuilderOpeningComponent::RefreshTickAndState()
{
	const bool bMoving = PartStates.ContainsByPredicate([](const FPartState& P) { return P.Current != P.Target; });
	SetComponentTickEnabled(bMoving);
	SetState(ComputeState());
}

ELevelBuilderOpenState ULevelBuilderOpeningComponent::ComputeState() const
{
	if (PartStates.ContainsByPredicate([](const FPartState& P) { return P.Target > P.Current; }))
	{
		return ELevelBuilderOpenState::Opening;
	}
	if (PartStates.ContainsByPredicate([](const FPartState& P) { return P.Target < P.Current; }))
	{
		return ELevelBuilderOpenState::Closing;
	}
	return GetOpenAmount_Implementation() > 0.f ? ELevelBuilderOpenState::Open : ELevelBuilderOpenState::Closed;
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

const ULevelBuilderOpeningComponent::FPartState* ULevelBuilderOpeningComponent::FindState(FName Name) const
{
	return PartStates.FindByPredicate([Name](const FPartState& P) { return P.Name == Name; });
}

const FLevelBuilderPartSpec* ULevelBuilderOpeningComponent::FindSpecPart(FName Name) const
{
	return Spec.Parts.FindByPredicate([Name](const FLevelBuilderPartSpec& P) { return P.ComponentName == Name; });
}
