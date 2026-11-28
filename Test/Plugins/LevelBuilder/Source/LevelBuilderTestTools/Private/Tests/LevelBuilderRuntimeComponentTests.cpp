// 기본 컴포넌트·테스트 대역으로 하는 런타임 테스트(대역이 이 모듈에 있어 여기 둔다).
// 기대값은 계획의 수치(Z +90°, X 30 cm, 문 1.0/s·창 0.6/s)와 시험 장치의 닫힌 자세에서 손으로 계산한 리터럴이다.

#include "Components/SceneComponent.h"
#include "GameFramework/Actor.h"
#include "LevelBuilderOpeningComponent.h"
#include "LevelBuilderRuntimeLibrary.h"
#include "LevelBuilderTestDoubleOpening.h"
#include "LevelBuilderTestRig.h"
#include "LevelBuilderTestWorld.h"
#include "Misc/AutomationTest.h"

#if WITH_DEV_AUTOMATION_TESTS

namespace LevelBuilderComponentTests
{
	constexpr EAutomationTestFlags Flags = EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter;

	/** 부품 둘과 기본 컴포넌트를 단 액터 */
	ULevelBuilderOpeningComponent* MakeDoor(const FLevelBuilderTestWorld& W, bool bWithMissing = false)
	{
		AActor* Actor = W.Spawn(AActor::StaticClass());
		LevelBuilderTestRig::AddTestParts(Actor);
		auto* Comp = Cast<ULevelBuilderOpeningComponent>(
			LevelBuilderTestRig::AddComponent(Actor, ULevelBuilderOpeningComponent::StaticClass(), TEXT("Opening")));
		ILevelBuilderOpening::Execute_ApplyOpeningSpec(Comp, LevelBuilderTestRig::MakeSpec(bWithMissing));
		return Comp;
	}

	USceneComponent* Part(AActor* Actor, FName Name)
	{
		return ULevelBuilderRuntimeLibrary::FindPartComponent(Actor, Name);
	}

	bool NearRot(const FRotator& A, const FRotator& B)
	{
		return A.Quaternion().AngularDistance(B.Quaternion()) < FMath::DegreesToRadians(0.1f);
	}
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderFindOpeningKindsTest, "LevelBuilder.Runtime.FindOpening.Kinds",
	LevelBuilderComponentTests::Flags)

bool FLevelBuilderFindOpeningKindsTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderComponentTests;
	FLevelBuilderTestWorld W;

	ULevelBuilderOpeningComponent* Comp = MakeDoor(W);
	TestEqual(TEXT("component implementer is found"), ULevelBuilderRuntimeLibrary::FindOpening(Comp->GetOwner()),
		static_cast<UObject*>(Comp));

	AActor* Double = W.Spawn(ALevelBuilderTestDoubleOpening::StaticClass());
	TestEqual(TEXT("actor implementer is found"), ULevelBuilderRuntimeLibrary::FindOpening(Double),
		static_cast<UObject*>(Double));

	AActor* Plain = W.Spawn(AActor::StaticClass());
	TestNull(TEXT("no implementer"), ULevelBuilderRuntimeLibrary::FindOpening(Plain));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderLibraryDoubleTest, "LevelBuilder.Runtime.Library.CallsThroughContract",
	LevelBuilderComponentTests::Flags)

bool FLevelBuilderLibraryDoubleTest::RunTest(const FString& Parameters)
{
	FLevelBuilderTestWorld W;
	auto* Double = Cast<ALevelBuilderTestDoubleOpening>(W.Spawn(ALevelBuilderTestDoubleOpening::StaticClass()));
	LevelBuilderTestRig::AddTestParts(Double);
	const FLevelBuilderOpeningSpec Spec = LevelBuilderTestRig::MakeSpec();
	ILevelBuilderOpening::Execute_ApplyOpeningSpec(Double, Spec);

	TestTrue(TEXT("set returns true"), ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Double, 0.7f, false));
	TestEqual(TEXT("double got alpha"), Double->LastAlpha, 0.7f);
	TestFalse(TEXT("double got bInstant=false"), Double->bLastInstant);
	TestEqual(TEXT("one call"), Double->SetCount, 1);
	TestEqual(TEXT("get through contract"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Double), 0.7f);

	FLevelBuilderOpeningSpec Got;
	TestTrue(TEXT("spec through contract"), ULevelBuilderRuntimeLibrary::GetActorOpeningSpec(Double, Got));
	TestTrue(TEXT("same spec"), Got == Spec);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderComponentInstantTest, "LevelBuilder.Runtime.Component.Instant",
	LevelBuilderComponentTests::Flags)

bool FLevelBuilderComponentInstantTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderComponentTests;
	FLevelBuilderTestWorld W;
	ULevelBuilderOpeningComponent* Comp = MakeDoor(W);
	AActor* Actor = Comp->GetOwner();

	TestTrue(TEXT("set returns true"), ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, true));
	TestEqual(TEXT("amount 1"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f);
	TestTrue(TEXT("swing panel yaw 90"), NearRot(Part(Actor, LevelBuilderTestRig::SwingPanel)->GetRelativeRotation(), FRotator(0, 90, 0)));
	TestTrue(TEXT("swing panel hinge stays"),
		Part(Actor, LevelBuilderTestRig::SwingPanel)->GetRelativeLocation().Equals(FVector(10, 0, 0), 0.1));
	// TestSlidePanel 닫힘 (0,20,100) yaw 90 에서 로컬 X 30 cm → 월드(부모) +Y 30
	TestTrue(TEXT("slide panel slid"), Part(Actor, LevelBuilderTestRig::SlidePanel)->GetRelativeLocation().Equals(FVector(0, 50, 100), 0.1));
	TestEqual(TEXT("state open"), Comp->GetOpenState(), ELevelBuilderOpenState::Open);

	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.f, true);
	TestTrue(TEXT("swing panel back"), Part(Actor, LevelBuilderTestRig::SwingPanel)->GetRelativeTransform().Equals(LevelBuilderTestRig::SwingPanelClosed(), 0.01));
	TestTrue(TEXT("slide panel back"), Part(Actor, LevelBuilderTestRig::SlidePanel)->GetRelativeTransform().Equals(LevelBuilderTestRig::SlidePanelClosed(), 0.01));
	TestEqual(TEXT("state closed"), Comp->GetOpenState(), ELevelBuilderOpenState::Closed);

	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 2.f, true);
	TestEqual(TEXT("2 clamps to 1"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f);
	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, -1.f, true);
	TestEqual(TEXT("-1 clamps to 0"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 0.f);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderComponentInterpolateTest, "LevelBuilder.Runtime.Component.Interpolate",
	LevelBuilderComponentTests::Flags)

bool FLevelBuilderComponentInterpolateTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderComponentTests;
	FLevelBuilderTestWorld W;
	ULevelBuilderOpeningComponent* Comp = MakeDoor(W);
	AActor* Actor = Comp->GetOwner();

	TestEqual(TEXT("door speed 1.0"), Comp->GetEffectiveOpenSpeed(), 1.0f);
	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, false);
	TestEqual(TEXT("state opening"), Comp->GetOpenState(), ELevelBuilderOpenState::Opening);
	TestEqual(TEXT("not moved before tick"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 0.f);

	W.Tick(0.25f);
	TestNearlyEqual(TEXT("0.25 s at 1.0/s"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 0.25f, 0.001f);

	for (int32 i = 0; i < 100 && Comp->GetOpenState() != ELevelBuilderOpenState::Open; ++i)
	{
		W.Tick(0.1f);
	}
	TestEqual(TEXT("reaches 1"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f);
	TestEqual(TEXT("state open"), Comp->GetOpenState(), ELevelBuilderOpenState::Open);
	TestFalse(TEXT("tick off when still"), Comp->IsComponentTickEnabled());
	TestTrue(TEXT("swing panel open"), NearRot(Part(Actor, LevelBuilderTestRig::SwingPanel)->GetRelativeRotation(), FRotator(0, 90, 0)));

	Comp->Close();
	TestEqual(TEXT("state closing"), Comp->GetOpenState(), ELevelBuilderOpenState::Closing);
	for (int32 i = 0; i < 100 && Comp->GetOpenState() != ELevelBuilderOpenState::Closed; ++i)
	{
		W.Tick(0.1f);
	}
	TestEqual(TEXT("back to 0"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 0.f);
	TestTrue(TEXT("swing panel closed"), Part(Actor, LevelBuilderTestRig::SwingPanel)->GetRelativeTransform().Equals(LevelBuilderTestRig::SwingPanelClosed(), 0.01));

	Comp->Toggle();
	TestEqual(TEXT("toggle opens"), Comp->GetOpenState(), ELevelBuilderOpenState::Opening);

	FLevelBuilderOpeningSpec WindowSpec = LevelBuilderTestRig::MakeSpec();
	WindowSpec.Kind = ELevelBuilderOpeningKind::Window;
	ILevelBuilderOpening::Execute_ApplyOpeningSpec(Comp, WindowSpec);
	TestEqual(TEXT("window speed 0.6"), Comp->GetEffectiveOpenSpeed(), 0.6f);
	Comp->OpenSpeed = 2.f;
	TestEqual(TEXT("explicit speed wins"), Comp->GetEffectiveOpenSpeed(), 2.f);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderComponentMissingPartTest, "LevelBuilder.Runtime.Component.MissingPart",
	LevelBuilderComponentTests::Flags)

bool FLevelBuilderComponentMissingPartTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderComponentTests;
	AddExpectedMessage(TEXT("part component 'TestMissing' not found"), ELogVerbosity::Warning,
		EAutomationExpectedMessageFlags::Contains, 1);
	FLevelBuilderTestWorld W;
	ULevelBuilderOpeningComponent* Comp = MakeDoor(W, true);
	AActor* Actor = Comp->GetOwner();

	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 1.f, true);
	TestTrue(TEXT("swing panel still opens"), NearRot(Part(Actor, LevelBuilderTestRig::SwingPanel)->GetRelativeRotation(), FRotator(0, 90, 0)));
	TestTrue(TEXT("slide panel still opens"), Part(Actor, LevelBuilderTestRig::SlidePanel)->GetRelativeLocation().Equals(FVector(0, 50, 100), 0.1));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderComponentSpecTest, "LevelBuilder.Runtime.Component.Spec",
	LevelBuilderComponentTests::Flags)

bool FLevelBuilderComponentSpecTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderComponentTests;
	FLevelBuilderTestWorld W;
	ULevelBuilderOpeningComponent* Comp = MakeDoor(W);
	const FLevelBuilderOpeningSpec Got = ILevelBuilderOpening::Execute_GetOpeningSpec(Comp);
	TestTrue(TEXT("spec stored"), Got == LevelBuilderTestRig::MakeSpec());
	TestEqual(TEXT("version"), Got.Version, 1);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderComponentPartInstantTest, "LevelBuilder.Runtime.Component.PartInstant",
	LevelBuilderComponentTests::Flags)

bool FLevelBuilderComponentPartInstantTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderComponentTests;
	using namespace LevelBuilderTestRig;
	AddExpectedMessage(TEXT("part 'NoSuchPart' not in spec, ignored"), ELogVerbosity::Warning,
		EAutomationExpectedMessageFlags::Contains, 1);
	AddExpectedMessage(TEXT("part 'TestFrame' does not move, ignored"), ELogVerbosity::Warning,
		EAutomationExpectedMessageFlags::Contains, 1);
	FLevelBuilderTestWorld W;
	ULevelBuilderOpeningComponent* Comp = MakeDoor(W);
	AActor* Actor = Comp->GetOwner();
	const FName Unknown(TEXT("NoSuchPart"));

	// 명세를 받은 직후(Set 전·컴포넌트 찾기 전)에도 부품 상태가 있다
	TestEqual(TEXT("swing panel 0 before any set"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SwingPanel), 0.f);
	TestEqual(TEXT("slide panel 0 before any set"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SlidePanel), 0.f);
	TestEqual(TEXT("unknown part -1"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, Unknown), -1.f);
	TestEqual(TEXT("fixed part 0"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, Frame), 0.f);

	TestTrue(TEXT("part set returns true"), ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SwingPanel, 1.f, true));
	TestEqual(TEXT("swing panel 1"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SwingPanel), 1.f);
	TestEqual(TEXT("slide panel still 0"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SlidePanel), 0.f);
	TestTrue(TEXT("swing panel yaw 90"), NearRot(Part(Actor, SwingPanel)->GetRelativeRotation(), FRotator(0, 90, 0)));
	TestTrue(TEXT("slide panel stays closed"), Part(Actor, SlidePanel)->GetRelativeTransform().Equals(SlidePanelClosed(), 0.01));
	TestEqual(TEXT("whole amount is the max"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f);
	TestEqual(TEXT("state open"), Comp->GetOpenState(), ELevelBuilderOpenState::Open);

	// 전체 값은 모든 움직이는 부품에 같은 값
	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.5f, true);
	TestEqual(TEXT("swing panel follows whole set"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SwingPanel), 0.5f);
	TestEqual(TEXT("slide panel follows whole set"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SlidePanel), 0.5f);
	TestEqual(TEXT("fixed part stays 0"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, Frame), 0.f);

	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SlidePanel, 1.f, true);
	TestEqual(TEXT("whole amount max after one part"), ULevelBuilderRuntimeLibrary::GetActorOpenAmount(Actor), 1.f);
	TestEqual(TEXT("swing panel untouched"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SwingPanel), 0.5f);
	// TestSlidePanel 닫힘 (0,20,100) yaw 90 에서 로컬 X 30 cm → 부모 +Y 30
	TestTrue(TEXT("slide panel slid"), Part(Actor, SlidePanel)->GetRelativeLocation().Equals(FVector(0, 50, 100), 0.1));

	// 모르는 부품·고정 부품은 경고 후 무시
	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, Unknown, 0.f, true);
	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, Frame, 1.f, true);
	TestEqual(TEXT("ignored sets leave swing panel"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SwingPanel), 0.5f);
	TestEqual(TEXT("ignored sets leave slide panel"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SlidePanel), 1.f);
	TestEqual(TEXT("fixed part still 0"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, Frame), 0.f);
	TestTrue(TEXT("frame not moved"), Part(Actor, Frame)->GetRelativeTransform().Equals(FTransform::Identity, 0.01));

	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SwingPanel, 2.f, true);
	TestEqual(TEXT("part 2 clamps to 1"), ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, SwingPanel), 1.f);
	ULevelBuilderRuntimeLibrary::SetActorOpenAmount(Actor, 0.f, true);
	TestEqual(TEXT("all closed"), Comp->GetOpenState(), ELevelBuilderOpenState::Closed);
	TestFalse(TEXT("no tick when still"), Comp->IsComponentTickEnabled());
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderComponentPartInterpolateTest, "LevelBuilder.Runtime.Component.PartInterpolate",
	LevelBuilderComponentTests::Flags)

bool FLevelBuilderComponentPartInterpolateTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderComponentTests;
	using namespace LevelBuilderTestRig;
	FLevelBuilderTestWorld W;
	ULevelBuilderOpeningComponent* Comp = MakeDoor(W);
	AActor* Actor = Comp->GetOwner();
	auto Amount = [Actor](FName Name) { return ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Actor, Name); };

	// 한 부품 열기: Opening → Open, 다른 부품은 그대로
	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SwingPanel, 1.f, false);
	TestEqual(TEXT("state opening"), Comp->GetOpenState(), ELevelBuilderOpenState::Opening);
	TestTrue(TEXT("ticks while moving"), Comp->IsComponentTickEnabled());
	W.Tick(0.25f);
	TestNearlyEqual(TEXT("swing panel 0.25 after 0.25 s at 1.0/s"), Amount(SwingPanel), 0.25f, 0.001f);
	TestEqual(TEXT("slide panel not moving"), Amount(SlidePanel), 0.f);
	for (int32 i = 0; i < 100 && Comp->GetOpenState() != ELevelBuilderOpenState::Open; ++i)
	{
		W.Tick(0.1f);
	}
	TestEqual(TEXT("swing panel reaches 1"), Amount(SwingPanel), 1.f);
	TestEqual(TEXT("state open"), Comp->GetOpenState(), ELevelBuilderOpenState::Open);
	TestFalse(TEXT("tick off when still"), Comp->IsComponentTickEnabled());
	TestTrue(TEXT("slide panel stays closed"), Part(Actor, SlidePanel)->GetRelativeTransform().Equals(SlidePanelClosed(), 0.01));

	// 그 부품 닫기: Closing → Closed
	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SwingPanel, 0.f, false);
	TestEqual(TEXT("state closing"), Comp->GetOpenState(), ELevelBuilderOpenState::Closing);
	for (int32 i = 0; i < 100 && Comp->GetOpenState() != ELevelBuilderOpenState::Closed; ++i)
	{
		W.Tick(0.1f);
	}
	TestEqual(TEXT("swing panel back to 0"), Amount(SwingPanel), 0.f);
	TestTrue(TEXT("swing panel closed pose"), Part(Actor, SwingPanel)->GetRelativeTransform().Equals(SwingPanelClosed(), 0.01));

	// 한 부품은 닫히고 다른 부품은 열리면 Opening 이 앞선다. 보간도 부품마다
	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SwingPanel, 1.f, true);
	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SwingPanel, 0.f, false);
	ULevelBuilderRuntimeLibrary::SetActorPartOpenAmount(Actor, SlidePanel, 1.f, false);
	TestEqual(TEXT("opening wins over closing"), Comp->GetOpenState(), ELevelBuilderOpenState::Opening);
	W.Tick(0.25f);
	TestNearlyEqual(TEXT("swing panel closing 0.75"), Amount(SwingPanel), 0.75f, 0.001f);
	TestNearlyEqual(TEXT("slide panel opening 0.25"), Amount(SlidePanel), 0.25f, 0.001f);
	for (int32 i = 0; i < 100 && Comp->IsComponentTickEnabled(); ++i)
	{
		W.Tick(0.1f);
	}
	TestEqual(TEXT("swing panel closed"), Amount(SwingPanel), 0.f);
	TestEqual(TEXT("slide panel open"), Amount(SlidePanel), 1.f);
	TestEqual(TEXT("state open (max > 0)"), Comp->GetOpenState(), ELevelBuilderOpenState::Open);

	// Toggle 은 개구부 전체: Open 이면 모두 닫는다
	Comp->Toggle();
	TestEqual(TEXT("toggle closes all"), Comp->GetOpenState(), ELevelBuilderOpenState::Closing);
	for (int32 i = 0; i < 100 && Comp->GetOpenState() != ELevelBuilderOpenState::Closed; ++i)
	{
		W.Tick(0.1f);
	}
	TestEqual(TEXT("slide panel closed by toggle"), Amount(SlidePanel), 0.f);
	return true;
}

#endif // WITH_DEV_AUTOMATION_TESTS
