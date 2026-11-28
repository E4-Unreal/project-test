#include "LevelBuilderTestRunner.h"

#include "AssetRegistry/AssetRegistryModule.h"
#include "AssetRegistry/IAssetRegistry.h"
#include "Dom/JsonObject.h"
#include "FileHelpers.h"
#include "HAL/FileManager.h"
#include "HAL/PlatformProcess.h"
#include "LevelBuilderLog.h"
#include "LevelBuilderOpeningDriver.h"
#include "LevelBuilderTestLogic.h"
#include "LevelSequence.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "MoviePipelineCameraSetting.h"
#include "MoviePipelineDeferredPasses.h"
#include "MoviePipelineImageSequenceOutput.h"
#include "MoviePipelineOutputSetting.h"
#include "MoviePipelinePrimaryConfig.h"
#include "MovieScene.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "UObject/Package.h"

using namespace LevelBuilderTestLogic;

namespace
{
	const TCHAR* SequenceSection = TEXT("/Script/AutomatedPerfTesting.AutomatedSequencePerfTestProjectSettings");
	const TCHAR* PresetName = TEXT("MRQ_LevelBuilderRecord");
	const TCHAR* Mp4OutputClass = TEXT("/Script/MovieRenderPipelineMP4Encoder.MoviePipelineMP4EncoderOutput");
	const TCHAR* InProcessExecutor = TEXT("/Script/MovieRenderPipelineCore.MoviePipelineInProcessExecutor");
	const TCHAR* Warmup = TEXT("warmup");
	constexpr double DefaultMovedMin = 10.0;

	TArray<FString> StringArray(const TSharedPtr<FJsonObject>& Obj, const TCHAR* Field)
	{
		TArray<FString> Out;
		if (Obj.IsValid())
		{
			Obj->TryGetStringArrayField(Field, Out);
		}
		return Out;
	}

	FString ObjectPath(const FString& Path)
	{
		return Path.Contains(TEXT(".")) ? Path : Path + TEXT(".") + FPackageName::GetShortName(Path);
	}

	FString EditorCmd()
	{
		return FPaths::ConvertRelativePathToFull(FPaths::Combine(FPaths::EngineDir(), TEXT("Binaries/Win64/UnrealEditor-Cmd.exe")));
	}

	FString ProjectFile()
	{
		return FPaths::ConvertRelativePathToFull(FPaths::GetProjectFilePath());
	}

	TSet<FString> Snapshot(const FString& Dir, const FString& Wildcard)
	{
		TArray<FString> Files;
		IFileManager::Get().FindFiles(Files, *(Dir / Wildcard), true, false);
		return TSet<FString>(Files);
	}

	bool WriteJson(const TSharedPtr<FJsonObject>& Obj, const FString& Path)
	{
		FString Text;
		const TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Text);
		FJsonSerializer::Serialize(Obj.ToSharedRef(), Writer);
		return FFileHelper::SaveStringToFile(Text, *Path, FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
	}

	TArray<TSharedPtr<FJsonValue>> NumberArray(std::initializer_list<double> Values)
	{
		TArray<TSharedPtr<FJsonValue>> Out;
		for (double V : Values)
		{
			Out.Add(MakeShared<FJsonValueNumber>(V));
		}
		return Out;
	}
}

FString ULevelBuilderTestRunner::UserSettingsBackupDir() const
{
	return FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir() / TEXT("LevelBuilder") / TEXT("GameUserSettings.bak"));
}

FString ULevelBuilderTestRunner::OutRoot(const FLevelBuilderTestOptions& Options) const
{
	return FPaths::ConvertRelativePathToFull(Options.OutDir / TEXT("levelbuilder"));
}

bool ULevelBuilderTestRunner::Progress(const FString& Step, float Fraction) const
{
	UE_LOG(LogLevelBuilder, Display, TEXT("TestRunner: %s (%.0f%%)"), *Step, Fraction * 100.f);
	return OnProgress && OnProgress(Step, Fraction);
}

bool ULevelBuilderTestRunner::BackupUserSettings(FString& OutError)
{
	if (RestoreUserSettings())
	{
		UE_LOG(LogLevelBuilder, Warning, TEXT("TestRunner: restored GameUserSettings.ini left by an interrupted run"));
	}
	const FString Config = FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir() / TEXT("Config"));
	TArray<FString> Dirs;
	IFileManager::Get().FindFiles(Dirs, *(Config / TEXT("*")), false, true);
	for (const FString& Dir : Dirs)
	{
		const FString Src = Config / Dir / TEXT("GameUserSettings.ini");
		if (FPaths::FileExists(Src) && IFileManager::Get().Copy(*(UserSettingsBackupDir() / Dir / TEXT("GameUserSettings.ini")), *Src) != COPY_OK)
		{
			OutError = FString::Printf(TEXT("backing up %s failed"), *Src);
			return false;
		}
	}
	return true;
}

bool ULevelBuilderTestRunner::RestoreUserSettings()
{
	const FString Backup = UserSettingsBackupDir();
	if (!IFileManager::Get().DirectoryExists(*Backup))
	{
		return false;
	}
	const FString Config = FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir() / TEXT("Config"));
	TArray<FString> Dirs;
	IFileManager::Get().FindFiles(Dirs, *(Backup / TEXT("*")), false, true);
	for (const FString& Dir : Dirs)
	{
		IFileManager::Get().Copy(*(Config / Dir / TEXT("GameUserSettings.ini")), *(Backup / Dir / TEXT("GameUserSettings.ini")));
	}
	IFileManager::Get().DeleteDirectory(*Backup, false, true);
	return true;
}

int32 ULevelBuilderTestRunner::LaunchGame(const FString& Params, float TimeoutSeconds, bool& bOutTimedOut)
{
	bOutTimedOut = false;
	FProcHandle Proc = FPlatformProcess::CreateProc(*EditorCmd(), *Params, false, true, true, nullptr, 0, nullptr, nullptr);
	if (!Proc.IsValid())
	{
		UE_LOG(LogLevelBuilder, Error, TEXT("TestRunner: cannot start %s"), *EditorCmd());
		return -1;
	}
	const double Start = FPlatformTime::Seconds();
	while (FPlatformProcess::IsProcRunning(Proc))
	{
		const double Elapsed = FPlatformTime::Seconds() - Start;
		bCancelled = bCancelled || (OnProgress && OnProgress(TEXT("running"), -1.f));
		if (Elapsed > TimeoutSeconds || bCancelled)
		{
			bOutTimedOut = Elapsed > TimeoutSeconds;
			FPlatformProcess::TerminateProc(Proc, true);
			FPlatformProcess::CloseProc(Proc);
			return -1;
		}
		FPlatformProcess::Sleep(0.5f);
	}
	int32 Code = -1;
	FPlatformProcess::GetProcReturnCode(Proc, &Code);
	FPlatformProcess::CloseProc(Proc);
	return Code;
}

bool ULevelBuilderTestRunner::Prepare(const FLevelBuilderTestOptions& Options, TArray<FSequenceInfo>& Out, FString& OutError)
{
	if (!IsSafeOutDir(Options.OutDir, OutError))
	{
		return false;
	}
	if (!Options.Map.StartsWith(TEXT("/Game/")) || !FPackageName::IsValidLongPackageName(Options.Map) || !IsSafeArg(Options.Map, OutError))
	{
		OutError = FString::Printf(TEXT("map '%s' is not a valid /Game/ package path"), *Options.Map);
		return false;
	}
	TSharedPtr<FJsonObject> Plan;
	if (!Options.PlanPath.IsEmpty())
	{
		FString Text;
		if (!FFileHelper::LoadFileToString(Text, *Options.PlanPath)
			|| !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Plan) || !Plan.IsValid())
		{
			OutError = FString::Printf(TEXT("cannot read plan %s"), *Options.PlanPath);
			return false;
		}
	}
	TArray<FString> Paths = Options.Sequences;
	if (Paths.IsEmpty())
	{
		IAssetRegistry& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>("AssetRegistry").Get();
		const FString Folder = FPackageName::GetLongPackagePath(Options.Map);
		Registry.ScanPathsSynchronous({Folder}, true);
		TArray<FAssetData> Assets;
		Registry.GetAssetsByPath(FName(*Folder), Assets, false);
		for (const FAssetData& A : Assets)
		{
			const FString Name = A.AssetName.ToString();
			if (A.AssetClassPath == ULevelSequence::StaticClass()->GetClassPathName() && Name.StartsWith(TEXT("LS_")) && Name.Contains(TEXT("_Bench_")))
			{
				Paths.Add(A.PackageName.ToString());
			}
		}
		Paths.Sort();
	}
	for (const FString& Path : Paths)
	{
		FSequenceInfo Info;
		Info.Path = FPackageName::ObjectPathToPackageName(Path);
		Info.Name = FPackageName::GetShortName(Info.Path);
		Info.OpeningId = OpeningIdOf(Info.Name);
		Info.Case = OpeningCaseOf(Info.Name);
		const bool bOpen = !Info.OpeningId.IsEmpty();
		if ((Options.Filter == TEXT("Open") && !bOpen) || (Options.Filter == TEXT("Turn") && bOpen))
		{
			continue;
		}
		if (!IsSafeArg(Info.Path, OutError))
		{
			return false;
		}
		const ULevelSequence* Seq = LoadObject<ULevelSequence>(nullptr, *ObjectPath(Info.Path));
		const UMovieScene* Scene = Seq ? Seq->GetMovieScene() : nullptr;
		if (!Scene)
		{
			OutError = FString::Printf(TEXT("cannot load sequence %s"), *Info.Path);
			return false;
		}
		const FFrameRate Tick = Scene->GetTickResolution();
		Info.Duration = Tick.AsSeconds(Scene->GetPlaybackRange().Size<FFrameNumber>());
		for (const FMovieSceneMarkedFrame& M : Scene->GetMarkedFrames())
		{
			Info.Markers.Add({M.Label, Tick.AsSeconds(M.FrameNumber)});
		}
		if (bOpen && Plan.IsValid())
		{
			const TSharedPtr<FJsonObject>* Openings = nullptr;
			const TSharedPtr<FJsonObject>* Entry = nullptr;
			if (Plan->TryGetObjectField(TEXT("openings"), Openings) && (*Openings)->TryGetObjectField(Info.OpeningId, Entry))
			{
				Info.Plan = *Entry;
				const TSharedPtr<FJsonObject>* Cases = nullptr;
				const TSharedPtr<FJsonObject>* CaseEntry = nullptr;
				if (!Info.Case.IsEmpty() && Info.Plan->TryGetObjectField(TEXT("cases"), Cases)
					&& (*Cases)->TryGetObjectField(Info.Case, CaseEntry))
				{
					Info.CasePlan = *CaseEntry;
				}
			}
		}
		Out.Add(MoveTemp(Info));
	}
	if (Out.IsEmpty())
	{
		OutError = FString::Printf(TEXT("no sequences to run (map %s, filter '%s')"), *Options.Map, *Options.Filter);
		return false;
	}
	return true;
}

TSharedPtr<FJsonObject> ULevelBuilderTestRunner::BenchOne(const FLevelBuilderTestOptions& Options, const FSequenceInfo& Seq)
{
	TSharedPtr<FJsonObject> Row = MakeShared<FJsonObject>();
	Row->SetStringField(TEXT("sequence"), Seq.Path);
	const FString CsvDir = FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir() / TEXT("Profiling") / TEXT("CSV"));
	const TSet<FString> Before = Snapshot(CsvDir, TEXT("*.csv"));
	const FString Log = OutRoot(Options) / TEXT("logs") / FString::Printf(TEXT("bench_%s.log"), *Seq.Name);
	// 맵·시퀀스는 -ini: 덮어쓰기로(ini 파일을 바꾸지 않음). 구조체 값 안에는 따옴표를 쓰지 않는다
	const FString Combo = FString::Printf(TEXT("(ComboName=%s,Map=%s,Sequence=%s)"), *Seq.Name, *ObjectPath(Options.Map), *ObjectPath(Seq.Path));
	const FString Params = FString::Join(TArray<FString>{
		Quote(ProjectFile()), TEXT("-game"), TEXT("-RenderOffscreen"), TEXT("-unattended"), TEXT("-nosound"), TEXT("-nosplash"),
		FString::Printf(TEXT("-ResX=%d"), Options.ResX), FString::Printf(TEXT("-ResY=%d"), Options.ResY), TEXT("-ForceRes"),
		TEXT("-gauntlet=AutomatedSequencePerfTest"), TEXT("-AutomatedPerfTest.TestID"), TEXT("-AutomatedPerfTest.DoCSVProfiler"), TEXT("-csvGpuStats"),
		Quote(TEXT("-ExecCmds=r.VSync 0,t.MaxFPS 0,r.GPUCsvStatsEnabled 1")),
		Quote(FString::Printf(TEXT("-ini:Engine:[%s]:MapsAndSequencesToTest=%s"), SequenceSection, *Combo)),
		Quote(FString::Printf(TEXT("-ini:Engine:[%s]:CSVOutputMode=Separate"), SequenceSection)),
		Quote(TEXT("-ABSLOG=") + Log)}, TEXT(" "));
	const double T0 = FPlatformTime::Seconds();
	bool bTimedOut = false;
	const int32 Code = LaunchGame(Params, Options.TimeoutSeconds, bTimedOut);
	Row->SetNumberField(TEXT("exit"), Code);
	Row->SetBoolField(TEXT("timed_out"), bTimedOut);
	Row->SetNumberField(TEXT("seconds"), FMath::RoundToDouble((FPlatformTime::Seconds() - T0) * 10.0) / 10.0);
	Row->SetStringField(TEXT("log"), Log);

	FString LogText;
	FFileHelper::LoadFileToString(LogText, *Log);
	Row->SetBoolField(TEXT("no_target"), LogText.Contains(ALevelBuilderOpeningDriver::NoTargetMarker));

	FString CsvFile;
	for (const FString& F : Snapshot(CsvDir, TEXT("*.csv")))
	{
		if (!Before.Contains(F) && F.Contains(TEXT("_Sequence_") + Seq.Name))
		{
			CsvFile = CsvDir / F;
		}
	}
	if (CsvFile.IsEmpty())
	{
		Row->SetStringField(TEXT("error"), FString::Printf(TEXT("no CSV (exit %d), log %s"), Code, *Log));
		return Row;
	}
	Row->SetStringField(TEXT("csv"), CsvFile);
	TArray<FMarker> Markers;
	for (const auto& M : Seq.Markers)
	{
		Markers.Add({M.Key, M.Value});
	}
	FString CsvText, Error;
	TArray<FSegmentStats> Stats;
	FFileHelper::LoadFileToString(CsvText, *CsvFile);
	if (!AggregateCsv(CsvText, SegmentsFromMarkers(Markers, Seq.Duration), {Warmup}, Stats, Error))
	{
		Row->SetStringField(TEXT("error"), Error);
		return Row;
	}
	TSharedPtr<FJsonObject> Segs = MakeShared<FJsonObject>();
	for (const FSegmentStats& S : Stats)
	{
		TSharedPtr<FJsonObject> O = MakeShared<FJsonObject>();
		O->SetNumberField(TEXT("frames"), S.Frames);
		O->SetNumberField(TEXT("fps_mean"), FMath::RoundToDouble(S.FpsMean * 10.0) / 10.0);
		O->SetNumberField(TEXT("frame_ms"), FMath::RoundToDouble(S.FrameMs * 100.0) / 100.0);
		O->SetNumberField(TEXT("gpu_ms"), FMath::RoundToDouble(S.GpuMs * 100.0) / 100.0);
		Segs->SetObjectField(S.Name, O);
	}
	Row->SetObjectField(TEXT("segments"), Segs);
	return Row;
}

bool ULevelBuilderTestRunner::EnsureRecordPreset(const FLevelBuilderTestOptions& Options, FString& OutPresetPath, FString& OutError)
{
	const FString Package = FPackageName::GetLongPackagePath(Options.Map) / PresetName;
	OutPresetPath = ObjectPath(Package);
	UMoviePipelinePrimaryConfig* Config = LoadObject<UMoviePipelinePrimaryConfig>(nullptr, *OutPresetPath, nullptr, LOAD_NoWarn | LOAD_Quiet);
	if (!Config)
	{
		UPackage* Pkg = CreatePackage(*Package);
		Config = NewObject<UMoviePipelinePrimaryConfig>(Pkg, PresetName, RF_Public | RF_Standalone | RF_Transactional);
		FAssetRegistryModule::AssetCreated(Config);
	}
	auto* Output = Cast<UMoviePipelineOutputSetting>(Config->FindOrAddSettingByClass(UMoviePipelineOutputSetting::StaticClass()));
	Output->OutputDirectory.Path = OutRoot(Options) / TEXT("frames");
	// 카메라마다 폴더: 여닫이는 push·pull 두 대를 같은 순간에 찍는다(모든 카메라 렌더), 회전은 한 대
	Output->FileNameFormat = TEXT("{sequence_name}/{camera_name}/{sequence_name}.{frame_number}");
	Output->OutputResolution = FIntPoint(Options.ResX, Options.ResY);
	Output->bUseCustomFrameRate = true;
	Output->OutputFrameRate = FFrameRate(Options.Fps, 1);
	Output->bOverrideExistingOutput = true;
	auto* Camera = Cast<UMoviePipelineCameraSetting>(Config->FindOrAddSettingByClass(UMoviePipelineCameraSetting::StaticClass()));
	Camera->bRenderAllCameras = true;
	Config->FindOrAddSettingByClass(UMoviePipelineDeferredPassBase::StaticClass());
	Config->FindOrAddSettingByClass(UMoviePipelineImageSequenceOutput_PNG::StaticClass());
	// MP4 출력 공개 헤더가 비공개 헤더를 포함해 직접 쓸 수 없으므로 클래스 경로로 불러온다
	UClass* Mp4 = StaticLoadClass(UMoviePipelineSetting::StaticClass(), nullptr, Mp4OutputClass);
	if (!Mp4)
	{
		OutError = FString::Printf(TEXT("%s not found (MovieRenderPipeline plugin)"), Mp4OutputClass);
		return false;
	}
	Config->FindOrAddSettingByClass(Mp4);
	Config->MarkPackageDirty();
	if (!UEditorLoadingAndSavingUtils::SavePackages({Config->GetPackage()}, false))
	{
		OutError = FString::Printf(TEXT("saving %s failed"), *Package);
		return false;
	}
	return true;
}

TSharedPtr<FJsonObject> ULevelBuilderTestRunner::RecordOne(const FLevelBuilderTestOptions& Options, const FSequenceInfo& Seq,
	const FString& Preset, bool& bOutJudgeOk)
{
	bOutJudgeOk = true;
	TSharedPtr<FJsonObject> Row = MakeShared<FJsonObject>();
	Row->SetStringField(TEXT("sequence"), Seq.Path);
	const FString Root = OutRoot(Options);
	const FString Frames = Root / TEXT("frames") / Seq.Name;
	IFileManager::Get().DeleteDirectory(*Frames, false, true); // 실행기 출력 폴더 안에서만 지운다
	IFileManager::Get().DeleteDirectory(*(Root / TEXT("keep") / Seq.Name), false, true); // 옛 면 이름 대표 프레임이 남지 않게
	const FString Log = Root / TEXT("logs") / FString::Printf(TEXT("record_%s.log"), *Seq.Name);
	const FString Params = FString::Join(TArray<FString>{
		Quote(ProjectFile()), ObjectPath(Options.Map), TEXT("-game"),
		TEXT("-LevelSequence=") + ObjectPath(Seq.Path), TEXT("-MoviePipelineConfig=") + Preset,
		TEXT("-MoviePipelineLocalExecutorClass=") + FString(InProcessExecutor),
		TEXT("-RenderOffscreen"), TEXT("-unattended"), TEXT("-nosound"), TEXT("-nosplash"),
		FString::Printf(TEXT("-ResX=%d"), Options.ResX), FString::Printf(TEXT("-ResY=%d"), Options.ResY), TEXT("-ForceRes"),
		TEXT("-NoLoadingScreen"), TEXT("-NoScreenMessages"), Quote(TEXT("-ABSLOG=") + Log)}, TEXT(" "));
	const double T0 = FPlatformTime::Seconds();
	bool bTimedOut = false;
	const int32 Code = LaunchGame(Params, Options.TimeoutSeconds, bTimedOut);
	Row->SetNumberField(TEXT("exit"), Code);
	Row->SetBoolField(TEXT("timed_out"), bTimedOut);
	Row->SetNumberField(TEXT("seconds"), FMath::RoundToDouble((FPlatformTime::Seconds() - T0) * 10.0) / 10.0);
	Row->SetStringField(TEXT("log"), Log);

	// 카메라 폴더: 여닫이는 push·pull 두 대(MRQ 모든 카메라 렌더), 회전은 한 대
	const bool bOpening = !Seq.OpeningId.IsEmpty();
	TArray<FString> Cameras;
	IFileManager::Get().FindFiles(Cameras, *(Frames / TEXT("*")), false, true);
	Cameras.Sort();
	const int32 Expected = FMath::RoundToInt(Seq.Duration * Options.Fps);
	Row->SetNumberField(TEXT("expected_frames"), Expected);
	TArray<FString> Errors;
	TArray<FString> Want = OpeningCameras();
	Want.Sort();
	if (bOpening ? Cameras != Want : Cameras.Num() != 1)
	{
		Errors.Add(FString::Printf(TEXT("cameras [%s], expected %s"), *FString::Join(Cameras, TEXT(",")),
			bOpening ? *FString::Join(Want, TEXT(",")) : TEXT("one")));
	}
	TSharedPtr<FJsonObject> CameraRows = MakeShared<FJsonObject>();
	for (const FString& Cam : Cameras)
	{
		const FString Dir = Frames / Cam;
		TArray<FString> Pngs, Mp4s;
		IFileManager::Get().FindFiles(Pngs, *(Dir / TEXT("*.png")), true, false);
		IFileManager::Get().FindFilesRecursive(Mp4s, *Dir, TEXT("*.mp4"), true, false);
		TSharedPtr<FJsonObject> C = MakeShared<FJsonObject>();
		C->SetNumberField(TEXT("png_frames"), Pngs.Num());
		C->SetNumberField(TEXT("mp4"), Mp4s.Num());
		if (Mp4s.Num() == 1)
		{
			const FString Video = bOpening ? Root / TEXT("videos") / TEXT("cameras") / (CameraVideoName(Seq.Name, Cam) + TEXT(".mp4"))
				: Root / TEXT("videos") / (VideoName(Seq.Name) + TEXT(".mp4"));
			IFileManager::Get().Move(*Video, *Mp4s[0], true, true);
			C->SetStringField(TEXT("video"), Video);
			if (!bOpening)
			{
				Row->SetStringField(TEXT("video"), Video);
			}
		}
		if (Pngs.Num() < Expected || Mp4s.Num() != 1)
		{
			Errors.Add(FString::Printf(TEXT("%s frames %d/%d, mp4 %d"), *Cam, Pngs.Num(), Expected, Mp4s.Num()));
		}
		CameraRows->SetObjectField(Cam, C);
	}
	Row->SetObjectField(TEXT("cameras"), CameraRows);
	if (!Errors.IsEmpty())
	{
		Row->SetStringField(TEXT("error"), FString::Printf(TEXT("%s (exit %d), log %s"), *FString::Join(Errors, TEXT("; ")), Code, *Log));
		IFileManager::Get().DeleteDirectory(*Frames, false, true);
		return Row;
	}

	// 대표 프레임: 여닫이는 구간 가운데(계획 frames_s, 면 공통), 회전은 마커 구간 가운데. 카메라마다 <카메라>.<구간>
	TArray<TPair<FString, double>> Picks;
	const TSharedPtr<FJsonObject>* FramesS = nullptr;
	if (Seq.Plan.IsValid() && Seq.Plan->TryGetObjectField(TEXT("frames_s"), FramesS))
	{
		for (const auto& Part : (*FramesS)->Values)
		{
			Picks.Add({Part.Key, Part.Value->AsNumber()});
		}
	}
	else
	{
		TArray<FMarker> Markers;
		for (const auto& M : Seq.Markers)
		{
			Markers.Add({M.Key, M.Value});
		}
		for (const FSegment& S : SegmentsFromMarkers(Markers, Seq.Duration))
		{
			Picks.Add({S.Name, Middle(S)});
		}
	}
	TMap<FString, TArray<FColor>> Images;
	int32 W = 0, H = 0;
	int32 Dots = 0;
	TSharedPtr<FJsonObject> Kept = MakeShared<FJsonObject>();
	for (const FString& Cam : Cameras)
	{
		for (const auto& Pick : Picks)
		{
			const FString Key = Cam + TEXT(".") + Pick.Key;
			const int32 Frame = FMath::RoundToInt(Pick.Value * Options.Fps);
			const FString Src = Frames / Cam / FString::Printf(TEXT("%s.%04d.png"), *Seq.Name, Frame);
			const FString Dst = Root / TEXT("keep") / Seq.Name / (Key + TEXT(".png"));
			TArray<FColor> Px;
			if (!LoadPng(Src, Px, W, H) || IFileManager::Get().Copy(*Dst, *Src) != COPY_OK)
			{
				Row->SetStringField(TEXT("error"), FString::Printf(TEXT("representative frame %s missing"), *Src));
				bOutJudgeOk = false;
				continue;
			}
			Dots += CountColorDots(Px);
			Kept->SetStringField(Key, Dst);
			Images.Add(Key, MoveTemp(Px));
		}
	}
	IFileManager::Get().DeleteDirectory(*Frames, false, true); // 대표 프레임만 남긴다
	Row->SetObjectField(TEXT("frames"), Kept);
	Row->SetNumberField(TEXT("color_dots"), Dots);
	bOutJudgeOk &= Dots == 0;
	// 구동 액터가 대상을 못 찾으면 화면이 움직여 보여도 계약 경로를 거치지 않았다
	FString LogText;
	FFileHelper::LoadFileToString(LogText, *Log);
	const bool bNoTarget = LogText.Contains(ALevelBuilderOpeningDriver::NoTargetMarker);
	Row->SetBoolField(TEXT("no_target"), bNoTarget);
	bOutJudgeOk &= !bNoTarget;

	if (bOpening)
	{
		Row->SetStringField(TEXT("opening"), Seq.OpeningId);
		Row->SetStringField(TEXT("case"), Seq.Case);
		TSharedPtr<FJsonObject> Faces = MakeShared<FJsonObject>();
		const TSharedPtr<FJsonObject>* JudgeBoxes = nullptr;
		const bool bHasJudge = Seq.CasePlan.IsValid() && Seq.CasePlan->TryGetObjectField(TEXT("judge_box"), JudgeBoxes);
		const TSharedPtr<FJsonObject>* PlanFaces = nullptr;
		const bool bHasPlan = Seq.Plan.IsValid() && Seq.Plan->TryGetObjectField(TEXT("faces"), PlanFaces);
		const double MovedMin = bHasPlan ? Seq.Plan->GetNumberField(TEXT("moved_min")) : DefaultMovedMin;

		// 제자리 복귀·사례 부품만 열림: 구동 액터 자세 사건(녹화 로그). 화소 복귀는 PC 마다 갈려 참고값으로만 남긴다
		TSharedPtr<FJsonObject> Pose = MakeShared<FJsonObject>();
		bool bPoseOk = false;
		if (!bHasPlan || !Seq.CasePlan.IsValid())
		{
			Pose->SetArrayField(TEXT("reasons"), {MakeShared<FJsonValueString>(TEXT("no plan: pose unknown"))});
		}
		else
		{
			FPoseTolerance Tol;
			Seq.Plan->TryGetNumberField(TEXT("pose_cycles"), Tol.Cycles);
			Seq.Plan->TryGetNumberField(TEXT("pose_tol_cm"), Tol.TolCm);
			Seq.Plan->TryGetNumberField(TEXT("pose_tol_deg"), Tol.TolDeg);
			Seq.Plan->TryGetNumberField(TEXT("pose_open_min_cm"), Tol.OpenMinCm);
			Seq.Plan->TryGetNumberField(TEXT("pose_open_min_deg"), Tol.OpenMinDeg);
			// 움직이는 부품 전체 = 계획 cases.All.parts(움직이는 부품이 하나뿐이어도 All 이 있다)
			const TSharedPtr<FJsonObject>* Cases = nullptr;
			const TSharedPtr<FJsonObject>* All = nullptr;
			const TArray<FString> Moving = Seq.Plan->TryGetObjectField(TEXT("cases"), Cases) && (*Cases)->TryGetObjectField(TEXT("All"), All)
				? StringArray(*All, TEXT("parts")) : TArray<FString>();
			const FPoseJudgement J = JudgePoses(ParseDriverPoseLines(LogText, Seq.Plan->GetStringField(TEXT("target_tag"))), Moving,
				StringArray(Seq.CasePlan, TEXT("parts")), Tol);
			bPoseOk = J.bOk && !Moving.IsEmpty();
			TArray<TSharedPtr<FJsonValue>> Reasons;
			for (const FString& R : J.Reasons)
			{
				Reasons.Add(MakeShared<FJsonValueString>(R));
			}
			if (Moving.IsEmpty())
			{
				Reasons.Add(MakeShared<FJsonValueString>(TEXT("plan has no cases.All.parts")));
			}
			Pose->SetArrayField(TEXT("reasons"), Reasons);
			Pose->SetNumberField(TEXT("cycles"), J.Cycles);
			TSharedPtr<FJsonObject> Parts = MakeShared<FJsonObject>();
			for (const auto& Part : J.Parts)
			{
				TSharedPtr<FJsonObject> M = MakeShared<FJsonObject>();
				M->SetNumberField(TEXT("open_cm"), FMath::RoundToDouble(Part.Value.OpenCm * 1000.0) / 1000.0);
				M->SetNumberField(TEXT("open_deg"), FMath::RoundToDouble(Part.Value.OpenDeg * 1000.0) / 1000.0);
				M->SetNumberField(TEXT("return_cm"), FMath::RoundToDouble(Part.Value.ReturnCm * 1000.0) / 1000.0);
				M->SetNumberField(TEXT("return_deg"), FMath::RoundToDouble(Part.Value.ReturnDeg * 1000.0) / 1000.0);
				Parts->SetObjectField(Part.Key, M);
			}
			Pose->SetObjectField(TEXT("parts"), Parts);
		}
		Pose->SetBoolField(TEXT("ok"), bPoseOk);
		Row->SetObjectField(TEXT("pose"), Pose);
		bOutJudgeOk &= bPoseOk;
		for (const FString& Face : OpeningCameras())
		{
			FVector4 Uv(0, 0, 1, 1);
			bool bFull = false;
			FString Why = bHasPlan ? FString() : TEXT("no plan: visibility unknown");
			const TSharedPtr<FJsonObject>* F = nullptr;
			if (bHasPlan && (*PlanFaces)->TryGetObjectField(Face, F))
			{
				const TArray<TSharedPtr<FJsonValue>>& Box = (*F)->GetArrayField(TEXT("screen_box"));
				Uv = FVector4(Box[0]->AsNumber(), Box[1]->AsNumber(), Box[2]->AsNumber(), Box[3]->AsNumber());
				bFull = (*F)->GetBoolField(TEXT("full")) && Uv.X >= 0 && Uv.Y >= 0 && Uv.Z <= 1 && Uv.W <= 1;
				Why = (*F)->GetStringField(TEXT("reason"));
			}
			// 화소 차이는 그 사례에서 움직이는 부품만 쓸고 지나가는 상자 안(계획에 없으면 개구부 전체 상자)
			FVector4 JudgeUv = Uv;
			const TArray<TSharedPtr<FJsonValue>>* Jb = nullptr;
			if (bHasJudge && (*JudgeBoxes)->TryGetArrayField(Face, Jb) && Jb->Num() == 4)
			{
				JudgeUv = FVector4((*Jb)[0]->AsNumber(), (*Jb)[1]->AsNumber(), (*Jb)[2]->AsNumber(), (*Jb)[3]->AsNumber());
			}
			const FString P = Face + TEXT(".");
			const TArray<FColor>* Closed = Images.Find(P + TEXT("closed"));
			const TArray<FColor>* Opening = Images.Find(P + TEXT("opening"));
			const TArray<FColor>* Open = Images.Find(P + TEXT("open"));
			const TArray<FColor>* End = Images.Find(P + TEXT("closed_end"));
			const double MovedOpening = Closed && Opening ? MeanAbsDiff(*Closed, *Opening, W, H, JudgeUv) : -1.0;
			const double MovedOpen = Closed && Open ? MeanAbsDiff(*Closed, *Open, W, H, JudgeUv) : -1.0;
			const double Moved = MovementDiff(MovedOpening, MovedOpen);
			const double Back = Closed && End ? MeanAbsDiff(*Closed, *End, W, H, JudgeUv) : -1.0;
			TSharedPtr<FJsonObject> O = MakeShared<FJsonObject>();
			O->SetNumberField(TEXT("moved_diff"), FMath::RoundToDouble(Moved * 100.0) / 100.0);
			O->SetNumberField(TEXT("moved_diff_opening"), FMath::RoundToDouble(MovedOpening * 100.0) / 100.0);
			O->SetNumberField(TEXT("moved_diff_open"), FMath::RoundToDouble(MovedOpen * 100.0) / 100.0);
			O->SetBoolField(TEXT("moved"), Moved > MovedMin);
			O->SetNumberField(TEXT("returned_pixels"), FMath::RoundToDouble(Back * 100.0) / 100.0); // 참고값(합격 판정 아님)
			O->SetBoolField(TEXT("full_view"), bFull);
			O->SetStringField(TEXT("reason"), Why);
			O->SetArrayField(TEXT("screen_box"), NumberArray({Uv.X, Uv.Y, Uv.Z, Uv.W}));
			O->SetArrayField(TEXT("judge_box"), NumberArray({JudgeUv.X, JudgeUv.Y, JudgeUv.Z, JudgeUv.W}));
			Faces->SetObjectField(Face, O);
			bOutJudgeOk &= Moved > MovedMin && bFull;
		}
		Row->SetObjectField(TEXT("faces"), Faces);
	}
	Row->SetBoolField(TEXT("ok"), bOutJudgeOk);
	return Row;
}

int32 ULevelBuilderTestRunner::Finish(const FString& Mode, const FLevelBuilderTestOptions& Options, TSharedPtr<FJsonObject> Report, int32 Code)
{
	RestoreUserSettings();
	FString Unsafe;
	if (!IsSafeOutDir(Options.OutDir, Unsafe))
	{
		UE_LOG(LogLevelBuilder, Error, TEXT("TestRunner: %s; no report written"), *Unsafe);
		LastReport.Reset();
		return Code;
	}
	Report->SetNumberField(TEXT("exit_code"), Code);
	Report->SetBoolField(TEXT("ok"), Code == ExitOk);
	Report->SetBoolField(TEXT("cancelled"), bCancelled);
	LastReport = OutRoot(Options) / FString::Printf(TEXT("levelbuilder_%s.json"), *Mode);
	if (!WriteJson(Report, LastReport))
	{
		UE_LOG(LogLevelBuilder, Error, TEXT("TestRunner: writing %s failed"), *LastReport);
		return ExitRunFailed;
	}
	UE_LOG(LogLevelBuilder, Display, TEXT("TestRunner: %s done, exit %d, report %s"), *Mode, Code, *LastReport);
	return Code;
}

int32 ULevelBuilderTestRunner::RunBench(const FLevelBuilderTestOptions& Options)
{
	bCancelled = false;
	TSharedPtr<FJsonObject> Report = MakeShared<FJsonObject>();
	Report->SetStringField(TEXT("mode"), TEXT("bench"));
	Report->SetStringField(TEXT("map"), Options.Map);
	TArray<FSequenceInfo> Seqs;
	FString Error;
	if (!Prepare(Options, Seqs, Error) || !BackupUserSettings(Error))
	{
		Report->SetStringField(TEXT("error"), Error);
		return Finish(TEXT("bench"), Options, Report, ExitRunFailed);
	}
	TSharedPtr<FJsonObject> Rows = MakeShared<FJsonObject>();
	int32 Code = ExitOk;
	for (int32 i = 0; i < Seqs.Num() && !bCancelled; ++i)
	{
		Progress(FString::Printf(TEXT("bench %s"), *Seqs[i].Name), float(i) / Seqs.Num());
		TSharedPtr<FJsonObject> Row = BenchOne(Options, Seqs[i]);
		if (Row->HasField(TEXT("error")))
		{
			Code = ExitRunFailed;
		}
		else if (Row->GetBoolField(TEXT("no_target")))
		{
			Code = FMath::Max(Code, ExitJudgeFailed);
		}
		Rows->SetObjectField(Seqs[i].Name, Row);
	}
	Report->SetObjectField(TEXT("sequences"), Rows);
	return Finish(TEXT("bench"), Options, Report, bCancelled ? ExitRunFailed : Code);
}

int32 ULevelBuilderTestRunner::RunRecord(const FLevelBuilderTestOptions& Options)
{
	bCancelled = false;
	TSharedPtr<FJsonObject> Report = MakeShared<FJsonObject>();
	Report->SetStringField(TEXT("mode"), TEXT("record"));
	Report->SetStringField(TEXT("map"), Options.Map);
	TArray<FSequenceInfo> Seqs;
	FString Error, Preset;
	if (!Prepare(Options, Seqs, Error) || !EnsureRecordPreset(Options, Preset, Error) || !BackupUserSettings(Error))
	{
		Report->SetStringField(TEXT("error"), Error);
		return Finish(TEXT("record"), Options, Report, ExitRunFailed);
	}
	Report->SetStringField(TEXT("preset"), Preset);
	TSharedPtr<FJsonObject> Rows = MakeShared<FJsonObject>();
	int32 Code = ExitOk;
	for (int32 i = 0; i < Seqs.Num() && !bCancelled; ++i)
	{
		Progress(FString::Printf(TEXT("record %s"), *Seqs[i].Name), float(i) / Seqs.Num());
		bool bJudgeOk = true;
		TSharedPtr<FJsonObject> Row = RecordOne(Options, Seqs[i], Preset, bJudgeOk);
		if (Row->HasField(TEXT("error")))
		{
			Code = ExitRunFailed;
		}
		else if (!bJudgeOk)
		{
			Code = FMath::Max(Code, ExitJudgeFailed);
		}
		Rows->SetObjectField(Seqs[i].Name, Row);
	}
	Report->SetObjectField(TEXT("sequences"), Rows);
	return Finish(TEXT("record"), Options, Report, bCancelled ? ExitRunFailed : Code);
}

int32 ULevelBuilderTestRunner::RunAll(const FLevelBuilderTestOptions& Options)
{
	const int32 Bench = RunBench(Options);
	if (bCancelled)
	{
		return Bench;
	}
	const int32 Record = RunRecord(Options);
	return Bench == ExitRunFailed || Record == ExitRunFailed ? ExitRunFailed : FMath::Max(Bench, Record);
}
