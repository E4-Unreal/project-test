// 테스트 실행기 순수 로직 테스트(LevelBuilder.Editor.TestRunner.*). 실제 프로세스 실행은 검증 단계의 실측으로 확인한다.
// 기대값은 계획의 구간 정의([마커 i, 마커 i+1)), 색 점 식, 판정 기준(움직임 > 10, 자세 복귀 ≤ 0.1 cm·0.1°, 열림 ≥ 1 cm 또는 1°)과
// 손으로 만든 견본의 리터럴이다.

#include "HAL/FileManager.h"
#include "LevelBuilderTestLogic.h"
#include "LevelBuilderTestRunner.h"
#include "Misc/AutomationTest.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"

#if WITH_DEV_AUTOMATION_TESTS

using namespace LevelBuilderTestLogic;

namespace LevelBuilderRunnerTests
{
	constexpr EAutomationTestFlags Flags = EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter;

	TArray<FColor> Solid(int32 W, int32 H, FColor C)
	{
		TArray<FColor> Px;
		Px.Init(C, W * H);
		return Px;
	}
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderRunnerSegmentsTest, "LevelBuilder.Editor.TestRunner.Segments", LevelBuilderRunnerTests::Flags)

bool FLevelBuilderRunnerSegmentsTest::RunTest(const FString& Parameters)
{
	// 여닫이 마커(일부, 순서 섞음) → [마커 i, 마커 i+1), 마지막은 끝(17 s)까지
	const TArray<FSegment> S = SegmentsFromMarkers(
		{{TEXT("open.opening"), 4.0}, {TEXT("warmup"), 0.0}, {TEXT("open.closed"), 3.0}, {TEXT("back.closed_end"), 16.0}}, 17.0);
	if (!TestEqual(TEXT("four segments"), S.Num(), 4))
	{
		return false;
	}
	TestEqual(TEXT("first is warmup"), S[0].Name, FString(TEXT("warmup")));
	TestEqual(TEXT("warmup ends at 3"), S[0].End, 3.0);
	TestEqual(TEXT("open.closed 3..4"), S[1].End, 4.0);
	TestEqual(TEXT("open.opening runs to the next marker"), S[2].End, 16.0);
	TestEqual(TEXT("last runs to the end"), S[3].End, 17.0);
	TestEqual(TEXT("middle of open.closed"), Middle(S[1]), 3.5);
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderRunnerCsvTest, "LevelBuilder.Editor.TestRunner.Csv", LevelBuilderRunnerTests::Flags)

bool FLevelBuilderRunnerCsvTest::RunTest(const FString& Parameters)
{
	// 견본: 프레임 4개(25·25·50·50 ms, 누적 0.025·0.05·0.1·0.15 s), GPU 20·20·40·40, 머리는 끝(HasHeaderRowAtEnd)
	const FString Csv = TEXT("FrameTime,GPUTime,Other\n25,20,1\n25,20,1\n50,40,1\n50,40,1\nFrameTime,GPUTime,Other\n[HasHeaderRowAtEnd],1\n");
	TArray<FSegmentStats> Out;
	FString Error;
	const TArray<FSegment> Segs = {{TEXT("warmup"), 0.0, 0.06}, {TEXT("fast"), 0.0, 0.06}, {TEXT("slow"), 0.06, 0.2}};
	// warmup 과 fast 가 겹치면 앞 구간(warmup)이 프레임을 가져간다: 겹치지 않게 다시
	const TArray<FSegment> Clean = {{TEXT("warmup"), 0.0, 0.03}, {TEXT("fast"), 0.03, 0.06}, {TEXT("slow"), 0.06, 0.2}};
	if (!TestTrue(TEXT("parses"), AggregateCsv(Csv, Clean, {TEXT("warmup")}, Out, Error)))
	{
		AddError(Error);
		return false;
	}
	if (!TestEqual(TEXT("warmup skipped"), Out.Num(), 2))
	{
		return false;
	}
	TestEqual(TEXT("fast frames"), Out[0].Frames, 1);
	TestNearlyEqual(TEXT("fast fps = 1000/25"), Out[0].FpsMean, 40.0, 1e-6);
	TestEqual(TEXT("slow frames"), Out[1].Frames, 2);
	TestNearlyEqual(TEXT("slow fps = 1000/50"), Out[1].FpsMean, 20.0, 1e-6);
	TestNearlyEqual(TEXT("slow gpu"), Out[1].GpuMs, 40.0, 1e-6);
	TestFalse(TEXT("no FrameTime column fails"), AggregateCsv(TEXT("A,B\n1,2\n"), Segs, {}, Out, Error));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderRunnerJudgeTest, "LevelBuilder.Editor.TestRunner.Judge", LevelBuilderRunnerTests::Flags)

bool FLevelBuilderRunnerJudgeTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderRunnerTests;
	const int32 W = 10, H = 10;
	const TArray<FColor> Closed = Solid(W, H, FColor(100, 100, 100));
	TArray<FColor> Open = Closed;
	for (int32 y = 0; y < 5; ++y) // 왼쪽 위 5×5 를 160 으로(문짝이 움직인 자리)
	{
		for (int32 x = 0; x < 5; ++x)
		{
			Open[y * W + x] = FColor(160, 160, 160);
		}
	}
	TestNearlyEqual(TEXT("whole frame diff = 60 * 25 / 100"), MeanAbsDiff(Closed, Open, W, H, FVector4(0, 0, 1, 1)), 15.0, 1e-6);
	TestNearlyEqual(TEXT("box diff = 60"), MeanAbsDiff(Closed, Open, W, H, FVector4(0, 0, 0.5, 0.5)), 60.0, 1e-6);
	TestNearlyEqual(TEXT("outside box = 0"), MeanAbsDiff(Closed, Open, W, H, FVector4(0.5, 0.5, 1, 1)), 0.0, 1e-6);
	TestTrue(TEXT("moved when > 10"), MeanAbsDiff(Closed, Open, W, H, FVector4(0, 0, 0.5, 0.5)) > 10.0);
	TArray<FColor> Back = Closed;
	Back[0] = FColor(101, 101, 101);
	TestTrue(TEXT("returned when <= 2"), MeanAbsDiff(Closed, Back, W, H, FVector4(0, 0, 1, 1)) <= 2.0);
	TestEqual(TEXT("size mismatch is -1"), MeanAbsDiff(Closed, Solid(2, 2, FColor::Black), W, H, FVector4(0, 0, 1, 1)), -1.0);

	TArray<FColor> Dots = Closed;
	Dots[1] = FColor(220, 80, 200);  // 분홍: R>G+60, B>G+40
	Dots[2] = FColor(40, 200, 60);   // 초록: G>R+60, G>B+60
	Dots[3] = FColor(200, 150, 100); // 주황: 해당 없음
	TestEqual(TEXT("two color dots"), CountColorDots(Dots), 2);
	TestEqual(TEXT("grey has none"), CountColorDots(Closed), 0);
	return true;
}

namespace LevelBuilderRunnerTests
{
	FString PoseLine(const TCHAR* Event, int32 Cycle, const TCHAR* Tag, const TCHAR* Part, double Cm, double Deg)
	{
		return FString::Printf(TEXT("[2026.11.29-07.00.00:000][120]LogLevelBuilder: Display: LEVELBUILDER_DRIVER_POSE event=%s cycle=%d tag=%s part=%s dloc_cm=%.4f drot_deg=%.4f"),
			Event, Cycle, Tag, Part, Cm, Deg);
	}

	FString JoinLines(std::initializer_list<FString> Lines)
	{
		return FString::Join(TArray<FString>(Lines), TEXT("\n"));
	}

	bool HasReason(const FPoseJudgement& J, const TCHAR* Text)
	{
		return J.Reasons.ContainsByPredicate([&](const FString& R) { return R.Contains(Text); });
	}
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderRunnerPoseTest, "LevelBuilder.Editor.TestRunner.Pose", LevelBuilderRunnerTests::Flags)

bool FLevelBuilderRunnerPoseTest::RunTest(const FString& Parameters)
{
	using namespace LevelBuilderRunnerTests;
	// 계획 기준: 복귀 ≤ 0.1 cm·0.1°, 사례 부품 열림 ≥ 1 cm 또는 ≥ 1°, 나머지 부품 ≤ 0.1, 주기 1
	const FPoseTolerance Tol;
	const TCHAR* D1 = TEXT("Space.Elem:D1");
	const TArray<FString> Both = {TEXT("Left"), TEXT("Right")};
	const TArray<FString> LeftOnly = {TEXT("Left")};
	const FString Normal = JoinLines({
		TEXT("[2026.11.29-07.00.00:000][  0]LogInit: Display: unrelated"),
		PoseLine(TEXT("open"), 1, D1, TEXT("Left"), 0.0, 90.0),
		PoseLine(TEXT("open"), 1, D1, TEXT("Right"), 0.0, 0.0),
		PoseLine(TEXT("open"), 1, TEXT("Space.Elem:D2"), TEXT("Left"), 0.0, 45.0), // 다른 태그
		TEXT("LogLevelBuilder: Display: LEVELBUILDER_DRIVER_POSE event=return cycle=x tag=Space.Elem:D1 part=Left dloc_cm=0 drot_deg=0"),
		TEXT("LogLevelBuilder: Display: LEVELBUILDER_DRIVER_POSE event=return cycle=1 tag=Space.Elem:D1 part=Left"),
		PoseLine(TEXT("return"), 1, D1, TEXT("Left"), 0.02, 0.03),
		PoseLine(TEXT("return"), 1, D1, TEXT("Right"), 0.0, 0.0)});
	const TArray<FPoseEvent> Events = ParseDriverPoseLines(Normal, D1);
	TestEqual(TEXT("other tag and broken lines skipped"), Events.Num(), 4);
	if (Events.Num() == 4)
	{
		TestEqual(TEXT("first event"), Events[0].Event, FString(TEXT("open")));
		TestEqual(TEXT("first part"), Events[0].Part, FString(TEXT("Left")));
		TestEqual(TEXT("first deg"), Events[0].DRotDeg, 90.0);
		TestEqual(TEXT("cycle"), Events[3].Cycle, 1);
	}
	const FPoseJudgement Ok = JudgePoses(Events, Both, LeftOnly, Tol);
	TestTrue(TEXT("normal: ok"), Ok.bOk);
	TestEqual(TEXT("normal: one cycle"), Ok.Cycles, 1);
	TestEqual(TEXT("normal: Left open max 90"), Ok.Parts.FindRef(TEXT("Left")).OpenDeg, 90.0);
	TestEqual(TEXT("normal: Left return max 0.02 cm"), Ok.Parts.FindRef(TEXT("Left")).ReturnCm, 0.02);

	// 복귀 0.5 cm 어긋남
	const FPoseJudgement Off = JudgePoses(ParseDriverPoseLines(JoinLines({
		PoseLine(TEXT("open"), 1, D1, TEXT("Left"), 0.0, 90.0), PoseLine(TEXT("open"), 1, D1, TEXT("Right"), 0.0, 0.0),
		PoseLine(TEXT("return"), 1, D1, TEXT("Left"), 0.5, 0.0), PoseLine(TEXT("return"), 1, D1, TEXT("Right"), 0.0, 0.0)}), D1),
		Both, LeftOnly, Tol);
	TestFalse(TEXT("return off 0.5 cm: fail"), Off.bOk);
	TestTrue(TEXT("return off reason"), HasReason(Off, TEXT("Left did not return")));

	// 사례가 아닌 부품이 움직임
	const FPoseJudgement Other = JudgePoses(ParseDriverPoseLines(JoinLines({
		PoseLine(TEXT("open"), 1, D1, TEXT("Left"), 0.0, 90.0), PoseLine(TEXT("open"), 1, D1, TEXT("Right"), 0.0, 45.0),
		PoseLine(TEXT("return"), 1, D1, TEXT("Left"), 0.0, 0.0), PoseLine(TEXT("return"), 1, D1, TEXT("Right"), 0.0, 0.0)}), D1),
		Both, LeftOnly, Tol);
	TestFalse(TEXT("other part moved: fail"), Other.bOk);
	TestTrue(TEXT("other part reason"), HasReason(Other, TEXT("Right moved while not opened")));

	// 사례 부품이 안 열림
	const FPoseJudgement Stuck = JudgePoses(ParseDriverPoseLines(JoinLines({
		PoseLine(TEXT("open"), 1, D1, TEXT("Left"), 0.5, 0.5), PoseLine(TEXT("open"), 1, D1, TEXT("Right"), 0.0, 0.0),
		PoseLine(TEXT("return"), 1, D1, TEXT("Left"), 0.0, 0.0), PoseLine(TEXT("return"), 1, D1, TEXT("Right"), 0.0, 0.0)}), D1),
		Both, LeftOnly, Tol);
	TestTrue(TEXT("case part stuck reason"), !Stuck.bOk && HasReason(Stuck, TEXT("Left did not open")));

	// 주기 빠짐(2 주기 기대)
	FPoseTolerance Two;
	Two.Cycles = 2;
	const FPoseJudgement Short = JudgePoses(Events, Both, LeftOnly, Two);
	TestTrue(TEXT("missing cycle reason"), !Short.bOk && HasReason(Short, TEXT("cycles 1 < 2")));

	// 부품 하나 사건 누락
	const FPoseJudgement Gap = JudgePoses(ParseDriverPoseLines(JoinLines({
		PoseLine(TEXT("open"), 1, D1, TEXT("Left"), 0.0, 90.0), PoseLine(TEXT("open"), 1, D1, TEXT("Right"), 0.0, 0.0),
		PoseLine(TEXT("return"), 1, D1, TEXT("Left"), 0.0, 0.0)}), D1),
		Both, LeftOnly, Tol);
	TestTrue(TEXT("missing return event reason"), !Gap.bOk && HasReason(Gap, TEXT("no return event for Right")));

	// 부품 컴포넌트 없음·사건 없음
	const FPoseJudgement Missing = JudgePoses(ParseDriverPoseLines(PoseLine(TEXT("missing"), 1, D1, TEXT("Right"), 0.0, 0.0), D1), Both, LeftOnly, Tol);
	TestTrue(TEXT("missing component reason"), !Missing.bOk && HasReason(Missing, TEXT("part Right component missing")));
	const FPoseJudgement None = JudgePoses({}, Both, LeftOnly, Tol);
	TestTrue(TEXT("no events reason"), !None.bOk && HasReason(None, TEXT("no pose events")));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderRunnerArgsTest, "LevelBuilder.Editor.TestRunner.CommandLine", LevelBuilderRunnerTests::Flags)

bool FLevelBuilderRunnerArgsTest::RunTest(const FString& Parameters)
{
	FString Error;
	TestTrue(TEXT("plain path ok"), IsSafeArg(TEXT("C:/Out/levelbuilder"), Error));
	TestFalse(TEXT("quote refused"), IsSafeArg(TEXT("a\"b"), Error));
	TestFalse(TEXT("newline refused"), IsSafeArg(TEXT("a\nb"), Error));
	TestFalse(TEXT("trailing backslash refused"), IsSafeArg(TEXT("C:\\Out\\"), Error));
	TestFalse(TEXT("empty refused"), IsSafeArg(TEXT(""), Error));
	TestEqual(TEXT("quote"), Quote(TEXT("C:/a b")), FString(TEXT("\"C:/a b\"")));
	TestFalse(TEXT("empty out dir refused"), IsSafeOutDir(TEXT(""), Error));
	TestFalse(TEXT("drive root refused"), IsSafeOutDir(TEXT("C:/"), Error));
	TestTrue(TEXT("normal out dir"), IsSafeOutDir(FPaths::ProjectSavedDir() / TEXT("LevelBuilderTestOut"), Error));
	// 여닫이 시퀀스 이름: _Bench_Open_ 뒤 첫 _ 앞이 ID, 나머지가 사례(사례 이름에는 _ 가 있을 수 있다)
	TestEqual(TEXT("door panel case id"), OpeningIdOf(TEXT("LS_DtSpace_Bench_Open_D1_Left")), FString(TEXT("D1")));
	TestEqual(TEXT("door panel case"), OpeningCaseOf(TEXT("LS_DtSpace_Bench_Open_D1_Left")), FString(TEXT("Left")));
	TestEqual(TEXT("window panel case id"), OpeningIdOf(TEXT("LS_DtSpace_Bench_Open_N3_Top_Right")), FString(TEXT("N3")));
	TestEqual(TEXT("window panel case keeps its _"), OpeningCaseOf(TEXT("LS_DtSpace_Bench_Open_N3_Top_Right")), FString(TEXT("Top_Right")));
	TestEqual(TEXT("all case id"), OpeningIdOf(TEXT("LS_DtSpace_Bench_Open_N1_All")), FString(TEXT("N1")));
	TestEqual(TEXT("all case"), OpeningCaseOf(TEXT("LS_DtSpace_Bench_Open_N1_All")), FString(TEXT("All")));
	TestEqual(TEXT("old name: id only"), OpeningIdOf(TEXT("LS_DtSpace_Bench_Open_D1")), FString(TEXT("D1")));
	TestEqual(TEXT("old name: no case"), OpeningCaseOf(TEXT("LS_DtSpace_Bench_Open_D1")), FString());
	TestEqual(TEXT("room sequence has no opening id"), OpeningIdOf(TEXT("LS_DtSpace_Bench_R01")), FString());
	TestEqual(TEXT("room sequence has no case"), OpeningCaseOf(TEXT("LS_DtSpace_Bench_R01")), FString());
	TestEqual(TEXT("door panel video"), VideoName(TEXT("LS_DtSpace_Bench_Open_D1_Left")), FString(TEXT("open_D1_Left")));
	TestEqual(TEXT("window panel video"), VideoName(TEXT("LS_DtSpace_Bench_Open_N3_Top_Right")), FString(TEXT("open_N3_Top_Right")));
	TestEqual(TEXT("old opening video"), VideoName(TEXT("LS_DtSpace_Bench_Open_D1")), FString(TEXT("open_D1")));
	TestEqual(TEXT("turn video"), VideoName(TEXT("LS_DtSpace_Bench_R01")), FString(TEXT("R01_turn")));
	TestEqual(TEXT("opening cameras: push first (camera cut)"), FString::Join(OpeningCameras(), TEXT(",")), FString(TEXT("push,pull")));
	TestEqual(TEXT("camera video"), CameraVideoName(TEXT("LS_DtSpace_Bench_Open_D1_Left"), TEXT("pull")), FString(TEXT("open_D1_Left_pull")));
	// 움직임 = max(닫힘 대 여는 중, 닫힘 대 열림): 미닫이 동시 열기는 열림이 닫힘과 비슷해 여는 중이 크다
	TestEqual(TEXT("opening frame wins"), MovementDiff(25.0, 3.0), 25.0);
	TestEqual(TEXT("open frame wins"), MovementDiff(12.0, 30.0), 30.0);
	TestEqual(TEXT("missing opening frame"), MovementDiff(-1.0, 14.0), 14.0);
	TestEqual(TEXT("both missing"), MovementDiff(-1.0, -1.0), -1.0);
	TestEqual(TEXT("sequence name from object path"), SequenceName(TEXT("/Game/A/LS_X.LS_X")), FString(TEXT("LS_X")));
	return true;
}

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FLevelBuilderRunnerBadOptionsTest, "LevelBuilder.Editor.TestRunner.BadOptions", LevelBuilderRunnerTests::Flags)

bool FLevelBuilderRunnerBadOptionsTest::RunTest(const FString& Parameters)
{
	// 잘못된 옵션은 게임을 띄우지 않고 실행 실패(1)로 끝나며, GameUserSettings 백업을 남기지 않는다
	ULevelBuilderTestRunner* Runner = NewObject<ULevelBuilderTestRunner>();
	FLevelBuilderTestOptions Options;
	Options.OutDir = FPaths::ProjectSavedDir() / TEXT("LevelBuilderTestOut");
	Options.Map = TEXT("/Engine/NotGame");
	TestEqual(TEXT("bad map is a run failure"), Runner->RunBench(Options), ULevelBuilderTestRunner::ExitRunFailed);
	TestTrue(TEXT("report written"), FPaths::FileExists(Runner->GetLastReportPath()));
	TestFalse(TEXT("no backup left"), IFileManager::Get().DirectoryExists(*Runner->UserSettingsBackupDir()));
	// 출력 폴더가 비면 보고서도 쓰지 않고 오류 로그만 남긴다(엉뚱한 곳에 쓰지 않음)
	AddExpectedMessage(TEXT("is empty or a drive root; no report written"), ELogVerbosity::Error,
		EAutomationExpectedMessageFlags::Contains, 1);
	Options.OutDir = TEXT("");
	Options.Map = TEXT("/Game/Spaces/X/Bench/L_X_Bench");
	TestEqual(TEXT("empty out dir is a run failure"), Runner->RunRecord(Options), ULevelBuilderTestRunner::ExitRunFailed);
	IFileManager::Get().DeleteDirectory(*(FPaths::ProjectSavedDir() / TEXT("LevelBuilderTestOut")), false, true);
	return true;
}

#endif // WITH_DEV_AUTOMATION_TESTS
