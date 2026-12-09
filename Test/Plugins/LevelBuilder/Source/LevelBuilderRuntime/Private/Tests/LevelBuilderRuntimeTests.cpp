// 런타임 모듈 단독 테스트: 대역 없이 되는 것만(동작 계산, 구현체 찾기의 단순 경우).
// 대역·기본 컴포넌트를 쓰는 테스트는 LevelBuilderTestTools 모듈에 있다.

#include "GameFramework/Actor.h"
#include "LevelBuilderOpeningContract.h"
#include "LevelBuilderRuntimeLibrary.h"
#include "Misc/AutomationTest.h"

#if WITH_DEV_AUTOMATION_TESTS

namespace LevelBuilderRuntimeTests
{
	constexpr EAutomationTestFlags Flags = EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter;

	FLevelBuilderMotion Rotate(const FVector& Axis, float Deg)
	{
		FLevelBuilderMotion M;
		M.Type = ELevelBuilderMotionType::Rotate;
		M.Axis = Axis;
		M.OpenAngleDeg = Deg;
		return M;
	}

	FLevelBuilderMotion Slide(const FVector& OffsetCm)
	{
		FLevelBuilderMotion M;
		M.Type = ELevelBuilderMotionType::Slide;
		M.OpenOffsetCm = OffsetCm;
		return M;
	}

	bool SameRot(const FQuat& A, const FRotator& B)
	{
		return A.AngularDistance(B.Quaternion()) < FMath::DegreesToRadians(0.1f);
	}
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderMotionEvaluateTest, "LevelBuilder.Runtime.Motion.Evaluate",
	LevelBuilderRuntimeTests::Flags)

bool FLevelBuilderMotionEvaluateTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderRuntimeTests;
	const FTransform Closed(FRotator::ZeroRotator, FVector(10, 0, 0));

	// 회전: Z 축 +90° 는 Alpha 0·0.5·1 에서 yaw 0·45·90, 위치(경첩)는 그대로
	const FLevelBuilderMotion Door = Rotate(FVector::UpVector, 90.f);
	TestTrue(TEXT("Alpha 0 is closed"), SameRot(Door.Evaluate(Closed, 0.f).GetRotation(), FRotator(0, 0, 0)));
	TestTrue(TEXT("Alpha 0.5 is half"), SameRot(Door.Evaluate(Closed, 0.5f).GetRotation(), FRotator(0, 45, 0)));
	TestTrue(TEXT("Alpha 1 is open"), SameRot(Door.Evaluate(Closed, 1.f).GetRotation(), FRotator(0, 90, 0)));
	TestEqual(TEXT("hinge stays"), Door.Evaluate(Closed, 1.f).GetLocation(), FVector(10, 0, 0));

	// 범위 밖은 잘라 낸다
	TestTrue(TEXT("Alpha 2 clamps to 1"), SameRot(Door.Evaluate(Closed, 2.f).GetRotation(), FRotator(0, 90, 0)));
	TestTrue(TEXT("Alpha -1 clamps to 0"), SameRot(Door.Evaluate(Closed, -1.f).GetRotation(), FRotator(0, 0, 0)));

	// 부호가 방향이다
	TestTrue(TEXT("negative angle opens the other way"),
		SameRot(Rotate(FVector::UpVector, -90.f).Evaluate(Closed, 1.f).GetRotation(), FRotator(0, -90, 0)));

	// 축은 부품 로컬: yaw 30 인 문이 Z +90 열리면 yaw 120
	const FTransform Turned(FRotator(0, 30, 0), FVector::ZeroVector);
	TestTrue(TEXT("local Z on a turned part"), SameRot(Door.Evaluate(Turned, 1.f).GetRotation(), FRotator(0, 120, 0)));

	// roll +25 는 X 축 −25° 와 같다(계약 헤더의 예)
	const FTransform Facing(FRotator(0, 90, 0), FVector::ZeroVector);
	TestTrue(TEXT("roll via local X"),
		SameRot(Rotate(FVector::ForwardVector, -25.f).Evaluate(Facing, 1.f).GetRotation(), FRotator(0, 90, 25)));

	// 축 길이는 상관없고, 0 이면 움직이지 않는다
	TestTrue(TEXT("axis length ignored"),
		SameRot(Rotate(FVector(0, 0, 5), 90.f).Evaluate(Closed, 1.f).GetRotation(), FRotator(0, 90, 0)));
	TestTrue(TEXT("zero axis does nothing"),
		SameRot(Rotate(FVector::ZeroVector, 90.f).Evaluate(Closed, 1.f).GetRotation(), FRotator(0, 0, 0)));

	// 미닫이: 부품 로컬 X 30 cm, yaw 90 이면 월드 +Y 로
	const FLevelBuilderMotion SlideMotion = Slide(FVector(30, 0, 0));
	TestTrue(TEXT("slide full"), SlideMotion.Evaluate(Facing, 1.f).GetLocation().Equals(FVector(0, 30, 0), 0.01));
	TestTrue(TEXT("slide half"), SlideMotion.Evaluate(Facing, 0.5f).GetLocation().Equals(FVector(0, 15, 0), 0.01));
	TestTrue(TEXT("slide keeps rotation"), SameRot(SlideMotion.Evaluate(Facing, 1.f).GetRotation(), FRotator(0, 90, 0)));

	// None 은 그대로
	FLevelBuilderMotion Fixed;
	TestTrue(TEXT("none keeps transform"), Fixed.Evaluate(Closed, 1.f).Equals(Closed));

	// 도우미는 같은 계산이다
	TestTrue(TEXT("library EvaluateMotion"),
		ULevelBuilderRuntimeLibrary::EvaluateMotion(Door, Closed, 1.f).Equals(Door.Evaluate(Closed, 1.f)));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderFindOpeningSimpleTest, "LevelBuilder.Runtime.FindOpening.None",
	LevelBuilderRuntimeTests::Flags)

bool FLevelBuilderFindOpeningSimpleTest::RunTest(const FString& Parameters)
{
	TestNull(TEXT("null actor"), ULevelBuilderRuntimeLibrary::FindOpening(nullptr));
	TestFalse(TEXT("null actor set"), ULevelBuilderRuntimeLibrary::SetActorOpenAmount(nullptr, 1.f, true));
	TestEqual(TEXT("null actor get"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(nullptr), -1.f);

	AActor* Plain = NewObject<AActor>(GetTransientPackage());
	TestNull(TEXT("actor without implementer"), ULevelBuilderRuntimeLibrary::FindOpening(Plain));
	TestFalse(TEXT("set on actor without implementer"), ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Plain, 1.f, true));
	TestEqual(TEXT("get on actor without implementer"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Plain), -1.f);
	FLevelBuilderOpeningSpec Spec;
	TestFalse(TEXT("spec on actor without implementer"), ULevelBuilderRuntimeLibrary::GetActorOpeningSpec(Plain, Spec));
	Plain->MarkAsGarbage();
	return true;
}

#endif // WITH_DEV_AUTOMATION_TESTS
