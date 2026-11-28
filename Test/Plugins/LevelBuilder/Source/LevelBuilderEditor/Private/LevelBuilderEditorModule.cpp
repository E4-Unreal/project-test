#include "Editor.h"
#include "Engine/World.h"
#include "LevelBuilderTestRunner.h"
#include "Logging/MessageLog.h"
#include "Misc/Paths.h"
#include "Misc/ScopedSlowTask.h"
#include "Modules/ModuleManager.h"
#include "ToolMenus.h"

#define LOCTEXT_NAMESPACE "LevelBuilderEditor"

namespace
{
	/** 지금 열린 맵이 /Game/Spaces/<Asset>/… 이면 그 공간의 벤치 맵·계획·출력 폴더를 기본값으로 */
	bool DefaultOptions(FLevelBuilderTestOptions& Out, FText& OutError)
	{
		const UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
		const FString Package = World ? World->GetOutermost()->GetName() : FString();
		TArray<FString> Parts;
		Package.ParseIntoArray(Parts, TEXT("/"));
		if (Parts.Num() < 3 || Parts[0] != TEXT("Game") || Parts[1] != TEXT("Spaces"))
		{
			OutError = FText::Format(LOCTEXT("NotSpace", "Open a space map under /Game/Spaces/<Asset>/ first (now: {0})"),
				FText::FromString(Package));
			return false;
		}
		const FString Asset = Parts[2];
		const FString Saved = FPaths::ConvertRelativePathToFull(FPaths::ProjectSavedDir() / TEXT("LevelBuilder") / Asset);
		Out.Map = FString::Printf(TEXT("/Game/Spaces/%s/Bench/L_%s_Bench"), *Asset, *Asset);
		Out.OutDir = Saved;
		const FString Plan = Saved / TEXT("bench_plan.json");
		Out.PlanPath = FPaths::FileExists(Plan) ? Plan : FString();
		return true;
	}

	/** 메뉴에서 실행: 진행은 알림 창(취소 가능), 결과는 메시지 로그 */
	void RunFromMenu(const FString Mode)
	{
		FMessageLog Log("LevelBuilder");
		FLevelBuilderTestOptions Options;
		FText Error;
		if (!DefaultOptions(Options, Error))
		{
			Log.Error(Error);
			Log.Open();
			return;
		}
		FScopedSlowTask Task(1.f, FText::Format(LOCTEXT("Running", "Level Builder: {0}"), FText::FromString(Mode)));
		Task.MakeDialog(true);
		ULevelBuilderTestRunner* Runner = NewObject<ULevelBuilderTestRunner>();
		Runner->AddToRoot();
		Runner->OnProgress = [&Task](const FString& Step, float Fraction)
		{
			if (Fraction >= 0.f)
			{
				Task.EnterProgressFrame(0.f, FText::FromString(Step));
			}
			else
			{
				Task.TickProgress();
			}
			return Task.ShouldCancel();
		};
		int32 Code = ULevelBuilderTestRunner::ExitRunFailed;
		if (Mode == TEXT("bench"))
		{
			Code = Runner->RunBench(Options);
		}
		else if (Mode == TEXT("record"))
		{
			Code = Runner->RunRecord(Options);
		}
		else
		{
			Code = Runner->RunAll(Options);
		}
		const FText Result = FText::Format(LOCTEXT("Done", "Level Builder {0}: exit {1}, report {2}"), FText::FromString(Mode),
			FText::AsNumber(Code), FText::FromString(Runner->GetLastReportPath()));
		Runner->RemoveFromRoot();
		if (Code == ULevelBuilderTestRunner::ExitOk)
		{
			Log.Info(Result);
		}
		else
		{
			Log.Error(Result);
		}
		Log.Open();
	}
}

/** 에디터 모듈: Tools 메뉴에 Level Builder > Run Bench / Run Record / Run All */
class FLevelBuilderEditorModule : public IModuleInterface
{
public:
	virtual void StartupModule() override
	{
		UToolMenus::RegisterStartupCallback(
			FSimpleMulticastDelegate::FDelegate::CreateRaw(this, &FLevelBuilderEditorModule::RegisterMenus));
	}

	virtual void ShutdownModule() override
	{
		UToolMenus::UnRegisterStartupCallback(this);
		UToolMenus::UnregisterOwner(this);
	}

private:
	void RegisterMenus()
	{
		FToolMenuOwnerScoped Owner(this);
		UToolMenu* Menu = UToolMenus::Get()->ExtendMenu("LevelEditor.MainMenu.Tools");
		FToolMenuSection& Section = Menu->AddSection("LevelBuilder", LOCTEXT("Section", "Level Builder"));
		const TPair<FString, FText> Entries[] = {
			{TEXT("bench"), LOCTEXT("RunBench", "Run Bench")},
			{TEXT("record"), LOCTEXT("RunRecord", "Run Record")},
			{TEXT("all"), LOCTEXT("RunAll", "Run All")}};
		for (const TPair<FString, FText>& Entry : Entries)
		{
			const FString Mode = Entry.Key;
			Section.AddMenuEntry(FName(*(TEXT("LevelBuilderRun_") + Mode)), Entry.Value,
				LOCTEXT("Tip", "Runs the space bench sequences in a separate game process (FPS) or records them with Movie Render Queue"),
				FSlateIcon(), FUIAction(FExecuteAction::CreateLambda([Mode]() { RunFromMenu(Mode); })));
		}
	}
};

IMPLEMENT_MODULE(FLevelBuilderEditorModule, LevelBuilderEditor)

#undef LOCTEXT_NAMESPACE
