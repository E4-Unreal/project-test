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
	Current = FMath::Clamp(Alpha, 0.f, 1.f);
	for (const FLevelBuilderPartSpec& Part : LastSpec.Parts)
	{
		USceneComponent* Comp = ULevelBuilderRuntimeLibrary::FindPartComponent(this, Part.ComponentName);
		if (!Comp)
		{
			UE_LOG(LogLevelBuilder, Warning, TEXT("%s: part component '%s' not found, skipped"), *GetName(),
				*Part.ComponentName.ToString());
			continue;
		}
		const FTransform& Closed = ClosedByName.FindOrAdd(Part.ComponentName, Comp->GetRelativeTransform());
		Comp->SetRelativeTransform(Part.Motion.Evaluate(Closed, Current));
	}
}

float ALevelBuilderTestDoubleOpening::GetOpenAmount_Implementation() const
{
	return Current;
}
