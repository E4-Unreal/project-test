#include "LevelBuilderOpeningContract.h"

FTransform FLevelBuilderMotion::Evaluate(const FTransform& Closed, float Alpha) const
{
	const float A = FMath::Clamp(Alpha, 0.f, 1.f);
	FTransform Out = Closed;
	switch (Type)
	{
	case ELevelBuilderMotionType::Rotate:
	{
		const FVector N = Axis.GetSafeNormal();
		if (!N.IsZero())
		{
			const FQuat Delta(N, FMath::DegreesToRadians(OpenAngleDeg * A));
			Out.SetRotation((Closed.GetRotation() * Delta).GetNormalized());
		}
		break;
	}
	case ELevelBuilderMotionType::Slide:
		Out.SetLocation(Closed.GetLocation() + Closed.GetRotation().RotateVector(OpenOffsetCm * A));
		break;
	case ELevelBuilderMotionType::None:
	default:
		break;
	}
	return Out;
}

bool FLevelBuilderMotion::operator==(const FLevelBuilderMotion& Other) const
{
	return Type == Other.Type && Axis.Equals(Other.Axis) && FMath::IsNearlyEqual(OpenAngleDeg, Other.OpenAngleDeg)
		&& OpenOffsetCm.Equals(Other.OpenOffsetCm);
}

bool FLevelBuilderPartSpec::operator==(const FLevelBuilderPartSpec& Other) const
{
	return ComponentName == Other.ComponentName && Role == Other.Role && Motion == Other.Motion;
}

bool FLevelBuilderOpeningSpec::operator==(const FLevelBuilderOpeningSpec& Other) const
{
	return Version == Other.Version && Id == Other.Id && Kind == Other.Kind && Parts == Other.Parts;
}
