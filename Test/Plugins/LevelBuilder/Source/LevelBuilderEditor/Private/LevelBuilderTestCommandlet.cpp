#include "LevelBuilderTestCommandlet.h"

#include "Dom/JsonObject.h"
#include "LevelBuilderLog.h"
#include "LevelBuilderTestRunner.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

ULevelBuilderTestCommandlet::ULevelBuilderTestCommandlet()
{
	IsClient = false;
	IsServer = false;
	IsEditor = true;
	LogToConsole = true;
}

int32 ULevelBuilderTestCommandlet::Main(const FString& Params)
{
	FString Mode = TEXT("all");
	FString Sequences;
	FLevelBuilderTestOptions Options;
	FParse::Value(*Params, TEXT("-mode="), Mode);
	FParse::Value(*Params, TEXT("-map="), Options.Map);
	FParse::Value(*Params, TEXT("-plan="), Options.PlanPath);
	FParse::Value(*Params, TEXT("-sequences="), Sequences);
	FParse::Value(*Params, TEXT("-filter="), Options.Filter);
	FParse::Value(*Params, TEXT("-out="), Options.OutDir);
	FParse::Value(*Params, TEXT("-resx="), Options.ResX);
	FParse::Value(*Params, TEXT("-resy="), Options.ResY);
	FParse::Value(*Params, TEXT("-fps="), Options.Fps);
	FParse::Value(*Params, TEXT("-timeout="), Options.TimeoutSeconds);
	Sequences.ParseIntoArray(Options.Sequences, TEXT(","), true);
	if (Options.Map.IsEmpty() && !Options.PlanPath.IsEmpty())
	{
		FString Text;
		TSharedPtr<FJsonObject> Plan;
		if (FFileHelper::LoadFileToString(Text, *Options.PlanPath)
			&& FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Plan) && Plan.IsValid())
		{
			Options.Map = Plan->GetStringField(TEXT("map"));
		}
	}
	ULevelBuilderTestRunner* Runner = NewObject<ULevelBuilderTestRunner>();
	Runner->AddToRoot();
	int32 Code = ULevelBuilderTestRunner::ExitRunFailed;
	if (Mode == TEXT("bench"))
	{
		Code = Runner->RunBench(Options);
	}
	else if (Mode == TEXT("record"))
	{
		Code = Runner->RunRecord(Options);
	}
	else if (Mode == TEXT("all"))
	{
		Code = Runner->RunAll(Options);
	}
	else
	{
		UE_LOG(LogLevelBuilder, Error, TEXT("LevelBuilderTest: -mode=%s (bench|record|all)"), *Mode);
	}
	UE_LOG(LogLevelBuilder, Display, TEXT("LevelBuilderTest: mode %s exit %d report %s"), *Mode, Code, *Runner->GetLastReportPath());
	Runner->RemoveFromRoot();
	return Code;
}
