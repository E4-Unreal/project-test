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

#endif // WITH_DEV_AUTOMATION_TESTS
