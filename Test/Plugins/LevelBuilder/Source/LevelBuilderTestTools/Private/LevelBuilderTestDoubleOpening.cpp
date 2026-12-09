#include "LevelBuilderTestDoubleOpening.h"

#include "Components/SceneComponent.h"
#include "LevelBuilderLog.h"
#include "LevelBuilderRuntimeLibrary.h"

ALevelBuilderTestDoubleOpening::ALevelBuilderTestDoubleOpening()
{
	RootComponent = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
}

void ALevelBuilderTestDoubleOpening::ApplyOpeningSpec_Implementation(const FLevelBuilderOpeningSpec& Spec)
{
	LastSpec = Spec;
	ClosedByName.Reset();
	CurrentByName.Reset();
}

FLevelBuilderOpeningSpec ALevelBuilderTestDoubleOpening::GetOpeningSpec_Implementation() const
{
	return LastSpec;
}

void ALevelBuilderTestDoubleOpening::SetOpenAmount_Implementation(float Alpha, bool bInstant)
{
	LastAlpha = Alpha;
	bLastInstant = bInstant;
	++SetCount;
	for (const FLevelBuilderPartSpec& Part : LastSpec.Parts)
	{
		if (Part.Motion.Type != ELevelBuilderMotionType::None)
		{
			MovePart(Part, Alpha);
		}
	}
}

float ALevelBuilderTestDoubleOpening::GetOpenAmount_Implementation() const
{
	float Max = 0.f;
	for (const TPair<FName, float>& Pair : CurrentByName)
	{
		Max = FMath::Max(Max, Pair.Value);
	}
	return Max;
}

void ALevelBuilderTestDoubleOpening::SetPartOpenAmount_Implementation(FName ComponentName, float Alpha, bool bInstant)
{
	LastPart = ComponentName;
	LastPartAlpha = Alpha;
	bLastInstant = bInstant;
	++PartSetCount;
	const FLevelBuilderPartSpec* Part = FindSpecPart(ComponentName);
	if (!Part)
	{
		UE_LOG(LogLevelBuilder, Warning, TEXT("%s: part '%s' not in spec, ignored"), *GetName(), *ComponentName.ToString());
		return;
	}
	if (Part->Motion.Type == ELevelBuilderMotionType::None)
	{
		UE_LOG(LogLevelBuilder, Warning, TEXT("%s: part '%s' does not move, ignored"), *GetName(), *ComponentName.ToString());
		return;
	}
	MovePart(*Part, Alpha);
}

float ALevelBuilderTestDoubleOpening::GetPartOpenAmount_Implementation(FName ComponentName) const
{
	const FLevelBuilderPartSpec* Part = FindSpecPart(ComponentName);
	if (!Part)
	{
		return -1.f;
	}
	return Part->Motion.Type == ELevelBuilderMotionType::None ? 0.f : CurrentByName.FindRef(ComponentName);
}

const FLevelBuilderPartSpec* ALevelBuilderTestDoubleOpening::FindSpecPart(FName Name) const
{
	return LastSpec.Parts.FindByPredicate([Name](const FLevelBuilderPartSpec& P) { return P.ComponentName == Name; });
}

void ALevelBuilderTestDoubleOpening::MovePart(const FLevelBuilderPartSpec& Part, float Alpha)
{
	const float A = FMath::Clamp(Alpha, 0.f, 1.f);
	CurrentByName.Add(Part.ComponentName, A);
	USceneComponent* Comp = ULevelBuilderRuntimeLibrary::FindPartComponent(this, Part.ComponentName);
	if (!Comp)
	{
		UE_LOG(LogLevelBuilder, Warning, TEXT("%s: part component '%s' not found, skipped"), *GetName(),
			*Part.ComponentName.ToString());
		return;
	}
	const FTransform& Closed = ClosedByName.FindOrAdd(Part.ComponentName, Comp->GetRelativeTransform());
	Comp->SetRelativeTransform(Part.Motion.Evaluate(Closed, A));
}
