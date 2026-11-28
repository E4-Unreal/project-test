// 여닫이 구동 액터 테스트: 태그로 찾은 대역에 OpenAmount 를 계약으로(즉시) 전하는지, TargetPart 면 그 부품만인지,
// 못 찾으면 표지를 남기는지.

#include "LevelBuilderOpeningDriver.h"
#include "LevelBuilderRuntimeLibrary.h"
#include "LevelBuilderTestDoubleOpening.h"
#include "LevelBuilderTestRig.h"
#include "LevelBuilderTestWorld.h"
#include "Misc/AutomationTest.h"

#if WITH_DEV_AUTOMATION_TESTS

namespace LevelBuilderDriverTests
{
	constexpr EAutomationTestFlags Flags = EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter;
	const FName Tag(TEXT("Space.Elem:T1"));
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderDriverSendsTest, "LevelBuilder.TestTools.Driver.Sends", LevelBuilderDriverTests::Flags)

bool FLevelBuilderDriverSendsTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderDriverTests;
	FLevelBuilderTestWorld W;
	auto* Door = Cast<ALevelBuilderTestDoubleOpening>(W.Spawn(ALevelBuilderTestDoubleOpening::StaticClass()));
	Door->Tags.Add(Tag);
	auto* Other = Cast<ALevelBuilderTestDoubleOpening>(W.Spawn(ALevelBuilderTestDoubleOpening::StaticClass()));
	auto* Driver = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
	Driver->TargetTag = Tag;

	W.Tick(0.1f);
	TestEqual(TEXT("one target found"), Driver->GetTargetCount(), 1);
	TestEqual(TEXT("first tick sends the current value"), Door->LastAlpha, 0.f);

	Driver->OpenAmount = 0.5f;
	W.Tick(0.1f);
	TestEqual(TEXT("target got 0.5"), Door->LastAlpha, 0.5f);
	TestTrue(TEXT("sent instantly"), Door->bLastInstant);
	const int32 Calls = Door->SetCount;

	W.Tick(0.1f);
	TestEqual(TEXT("unchanged value is not resent"), Door->SetCount, Calls);
	TestEqual(TEXT("untagged actor untouched"), Other->SetCount, 0);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderDriverPartTest, "LevelBuilder.TestTools.Driver.Part", LevelBuilderDriverTests::Flags)

bool FLevelBuilderDriverPartTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderDriverTests;
	FLevelBuilderTestWorld W;
	auto* Door = Cast<ALevelBuilderTestDoubleOpening>(W.Spawn(ALevelBuilderTestDoubleOpening::StaticClass()));
	Door->Tags.Add(Tag);
	LevelBuilderTestRig::AddTestParts(Door);
	ILevelBuilderOpening::Execute_ApplyOpeningSpec(Door, LevelBuilderTestRig::MakeSpec());
	auto* Driver = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
	Driver->TargetTag = Tag;
	Driver->TargetPart = LevelBuilderTestRig::SwingPanel;

	Driver->OpenAmount = 0.5f;
	W.Tick(0.1f);
	TestEqual(TEXT("part call sent"), Door->PartSetCount, 1);
	TestEqual(TEXT("part name passed"), Door->LastPart, LevelBuilderTestRig::SwingPanel);
	TestEqual(TEXT("part value passed"), Door->LastPartAlpha, 0.5f);
	TestTrue(TEXT("part sent instantly"), Door->bLastInstant);
	TestEqual(TEXT("whole-opening call not used"), Door->SetCount, 0);
	TestEqual(TEXT("only that part opened"),
		ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Door, LevelBuilderTestRig::SwingPanel), 0.5f);
	TestEqual(TEXT("other part stays closed"),
		ULevelBuilderRuntimeLibrary::GetActorPartOpenAmount(Door, LevelBuilderTestRig::SlidePanel), 0.f);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderDriverLateTargetTest, "LevelBuilder.TestTools.Driver.LateAndMissing",
	LevelBuilderDriverTests::Flags)

bool FLevelBuilderDriverLateTargetTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderDriverTests;
	AddExpectedMessage(TEXT("LEVELBUILDER_DRIVER_NO_TARGET tag=Space.Elem:Nope"), ELogVerbosity::Warning,
		EAutomationExpectedMessageFlags::Contains, 1);
	FLevelBuilderTestWorld W;

	// 늦게 붙는 대상(Level Instance 스트리밍)도 틱마다 다시 찾아 잡는다
	auto* Driver = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
	Driver->TargetTag = Tag;
	Driver->OpenAmount = 1.f;
	W.Tick(0.5f);
	TestEqual(TEXT("no target yet"), Driver->GetTargetCount(), 0);
	auto* Door = Cast<ALevelBuilderTestDoubleOpening>(W.Spawn(ALevelBuilderTestDoubleOpening::StaticClass()));
	Door->Tags.Add(Tag);
	W.Tick(0.1f);
	TestEqual(TEXT("late target found"), Driver->GetTargetCount(), 1);
	TestEqual(TEXT("late target got the value"), Door->LastAlpha, 1.f);

	// 3 s 안에 못 찾으면 표지 한 번(그 뒤 틱에서는 다시 남기지 않음)
	auto* Lost = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
	Lost->TargetTag = TEXT("Space.Elem:Nope");
	for (int32 i = 0; i < 40; ++i)
	{
		W.Tick(0.1f);
	}
	TestEqual(TEXT("still no target"), Lost->GetTargetCount(), 0);
	return true;
}

namespace LevelBuilderDriverTests
{
	/** 태그 단 대역 + 시험 부품·명세(TestSwingPanel Rotate Z +90°, TestSlidePanel Slide 30 cm) */
	ALevelBuilderTestDoubleOpening* SpawnRigDoor(FLevelBuilderTestWorld& W, bool bWithMissing = false)
	{
		auto* Door = Cast<ALevelBuilderTestDoubleOpening>(W.Spawn(ALevelBuilderTestDoubleOpening::StaticClass()));
		Door->Tags.Add(Tag);
		LevelBuilderTestRig::AddTestParts(Door);
		ILevelBuilderOpening::Execute_ApplyOpeningSpec(Door, LevelBuilderTestRig::MakeSpec(bWithMissing));
		return Door;
	}

	/** 값 목록을 차례로 한 틱씩 */
	void Drive(FLevelBuilderTestWorld& W, ALevelBuilderOpeningDriver* Driver, std::initializer_list<float> Values)
	{
		for (float V : Values)
		{
			Driver->OpenAmount = V;
			W.Tick(0.1f);
		}
	}

	const FLevelBuilderDriverPoseEvent* FindEvent(const ALevelBuilderOpeningDriver* Driver, const TCHAR* Event, int32 Cycle, FName Part)
	{
		return Driver->GetPoseEvents().FindByPredicate([&](const FLevelBuilderDriverPoseEvent& E)
			{ return E.Event == Event && E.Cycle == Cycle && E.Part == Part; });
	}
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderDriverPoseEventsTest, "LevelBuilder.TestTools.Driver.PoseEvents", LevelBuilderDriverTests::Flags)

bool FLevelBuilderDriverPoseEventsTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderDriverTests;
	using LevelBuilderTestRig::SlidePanel;
	using LevelBuilderTestRig::SwingPanel;
	{
		// 한 부품(TestSwingPanel)만 두 주기: 사건은 움직이는 부품 둘 다(열리지 않은 부품도 자세를 본다)
		FLevelBuilderTestWorld W;
		SpawnRigDoor(W);
		auto* Driver = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
		Driver->TargetTag = Tag;
		Driver->TargetPart = SwingPanel;
		// 닫힘 구간의 반복된 0 은 return 이 아니다
		Drive(W, Driver, {0.f, 0.f, 0.f});
		TestEqual(TEXT("closed zeros make no events"), Driver->GetPoseEvents().Num(), 0);
		Drive(W, Driver, {0.5f, 1.f, 1.f, 0.5f, 0.f, 0.f, 0.f, 0.5f, 1.f, 0.5f, 0.f});
		TestEqual(TEXT("2 parts x (open, return) x 2 cycles"), Driver->GetPoseEvents().Num(), 8);
		for (int32 Cycle : {1, 2})
		{
			const FLevelBuilderDriverPoseEvent* Open = FindEvent(Driver, TEXT("open"), Cycle, SwingPanel);
			const FLevelBuilderDriverPoseEvent* Back = FindEvent(Driver, TEXT("return"), Cycle, SwingPanel);
			const FLevelBuilderDriverPoseEvent* Still = FindEvent(Driver, TEXT("open"), Cycle, SlidePanel);
			if (!TestNotNull(TEXT("open event"), Open) || !TestNotNull(TEXT("return event"), Back) || !TestNotNull(TEXT("other part event"), Still))
			{
				return false;
			}
			TestNearlyEqual(FString::Printf(TEXT("cycle %d open 90 deg"), Cycle), Open->DRotDeg, 90.0, 0.01);
			TestNearlyEqual(FString::Printf(TEXT("cycle %d open 0 cm (hinge at origin)"), Cycle), Open->DLocCm, 0.0, 0.01);
			TestNearlyEqual(FString::Printf(TEXT("cycle %d return 0 deg"), Cycle), Back->DRotDeg, 0.0, 0.01);
			TestNearlyEqual(FString::Printf(TEXT("cycle %d return 0 cm"), Cycle), Back->DLocCm, 0.0, 0.01);
			TestNearlyEqual(FString::Printf(TEXT("cycle %d other part 0 cm"), Cycle), Still->DLocCm, 0.0, 0.01);
			TestNearlyEqual(FString::Printf(TEXT("cycle %d other part 0 deg"), Cycle), Still->DRotDeg, 0.0, 0.01);
		}
	}
	{
		// 열린 값에서 늦게 찾은 대상은 기준을 잡지 않고, 0 이 온 뒤에 잡는다
		FLevelBuilderTestWorld W;
		auto* Driver = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
		Driver->TargetTag = Tag;
		Drive(W, Driver, {1.f});
		SpawnRigDoor(W);
		Drive(W, Driver, {1.f, 1.f});
		TestEqual(TEXT("late target found while open"), Driver->GetTargetCount(), 1);
		TestEqual(TEXT("no baseline from open pose"), Driver->GetPoseEvents().Num(), 0);
		Drive(W, Driver, {0.f, 1.f});
		const FLevelBuilderDriverPoseEvent* Open = FindEvent(Driver, TEXT("open"), 1, SwingPanel);
		TestTrue(TEXT("baseline from closed pose: open 90 deg"), Open && FMath::IsNearlyEqual(Open->DRotDeg, 90.0, 0.01));
		const FLevelBuilderDriverPoseEvent* Slid = FindEvent(Driver, TEXT("open"), 1, SlidePanel);
		TestTrue(TEXT("whole opening: slide 30 cm"), Slid && FMath::IsNearlyEqual(Slid->DLocCm, 30.0, 0.01));
	}
	{
		// 부품 컴포넌트가 없으면 missing 사건
		FLevelBuilderTestWorld W;
		SpawnRigDoor(W, true);
		auto* Driver = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
		Driver->TargetTag = Tag;
		Driver->TargetPart = SwingPanel;
		Drive(W, Driver, {0.f});
		TestNotNull(TEXT("missing part reported"), FindEvent(Driver, TEXT("missing"), 1, LevelBuilderTestRig::Missing));
	}
	{
		// 대상이 없거나 명세가 없으면 사건 0, 크래시 없음
		FLevelBuilderTestWorld W;
		auto* Driver = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
		Driver->TargetTag = TEXT("Space.Elem:None");
		Driver->FindTimeoutSeconds = 100.f;
		Drive(W, Driver, {0.f, 1.f, 0.f});
		TestEqual(TEXT("no target: no events"), Driver->GetPoseEvents().Num(), 0);
		auto* Bare = Cast<ALevelBuilderTestDoubleOpening>(W.Spawn(ALevelBuilderTestDoubleOpening::StaticClass()));
		Bare->Tags.Add(Tag);
		auto* NoSpec = Cast<ALevelBuilderOpeningDriver>(W.Spawn(ALevelBuilderOpeningDriver::StaticClass()));
		NoSpec->TargetTag = Tag;
		Drive(W, NoSpec, {0.f, 1.f, 0.f});
		TestEqual(TEXT("no spec: no events"), NoSpec->GetPoseEvents().Num(), 0);
	}
	return true;
}

#endif // WITH_DEV_AUTOMATION_TESTS
