#pragma once

#include "CoreMinimal.h"
#include "UObject/Object.h"
#include "LevelBuilderTestRunner.generated.h"

class FJsonObject;

/** 테스트 실행기 옵션 */
USTRUCT(BlueprintType)
struct LEVELBUILDEREDITOR_API FLevelBuilderTestOptions
{
	GENERATED_BODY()

	/** 벤치 맵(/Game/…/L_<Asset>_Bench) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Map;

	/** 시퀀스 경로. 비면 맵 폴더의 LS_*_Bench_* 전부 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	TArray<FString> Sequences;

	/** Turn(회전 시퀀스만) · Open(여닫이 시퀀스만) · 빈 값(전부) */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString Filter;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	int32 ResX = 1920;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	int32 ResY = 1080;

	/** 녹화 프레임률 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	int32 Fps = 30;

	/** 출력 폴더. 실행기는 <OutDir>/levelbuilder/ 안에만 쓰고 지운다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString OutDir;

	/** bench_plan.json(개구부 카메라 투영 상자·대표 프레임). 없으면 여닫이 판정은 화면 전체로 하고 전체 보임은 모름 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	FString PlanPath;

	/** 게임 프로세스 하나의 시간 제한(s). 넘으면 프로세스를 끝내고 실패로 적는다 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "LevelBuilder")
	float TimeoutSeconds = 900.f;
};

/**
 * 언리얼 안의 벤치·녹화 실행기. 측정은 늘 별도 게임 프로세스(-game -RenderOffscreen)에서 한다(에디터 창 안 측정은 FPS 가 왜곡된다).
 * - bench: 시퀀스마다 AutomatedPerfTesting(-gauntlet=AutomatedSequencePerfTest)을 띄우고 CSV 를 마커 구간별 FPS·GPU 시간으로 낸다.
 *   맵·시퀀스는 -ini: 명령행 덮어쓰기로 주므로 DefaultEngine.ini 를 바꾸지 않는다
 * - record: Movie Render Queue 명령행 렌더(기본 실행기, 30 fps, PNG + MP4, 모든 카메라 렌더)로 카메라마다 영상·대표 프레임을
 *   만들고 판정한다(여닫이: push·pull 두 카메라가 같은 순간을 찍고 면마다 움직임·전체 보임, 녹화 로그의 구동 액터 자세 사건으로
 *   제자리 복귀·사례 부품만 열림, 대상 찾음. 공통: 색 점 0).
 *   PNG 는 대표 프레임만 남긴다. 여닫이 카메라 영상은 videos/cameras/<영상>_<카메라>.mp4(좌우 합성은 파이썬 lb.py record)
 * - 실행 중 Saved/Config/<플랫폼>/GameUserSettings.ini 를 고정 위치(Saved/LevelBuilder/)에 백업했다가 되돌린다.
 *   시작 때 남은 백업이 있으면 먼저 복원한다(강제 종료 대비)
 * 결과: <OutDir>/levelbuilder/levelbuilder_bench.json · levelbuilder_record.json, videos/, frames/
 */
UCLASS(Blueprintable, BlueprintType)
class LEVELBUILDEREDITOR_API ULevelBuilderTestRunner : public UObject
{
	GENERATED_BODY()

public:
	/** 종료 코드: 0 성공, 1 실행 실패, 2 판정 실패 */
	static constexpr int32 ExitOk = 0;
	static constexpr int32 ExitRunFailed = 1;
	static constexpr int32 ExitJudgeFailed = 2;

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	int32 RunBench(const FLevelBuilderTestOptions& Options);

	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	int32 RunRecord(const FLevelBuilderTestOptions& Options);

	/** bench 를 마친 뒤 record(동시에 돌리지 않는다). 두 종료 코드 중 큰 값 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	int32 RunAll(const FLevelBuilderTestOptions& Options);

	/** 마지막 결과 JSON 경로 */
	UFUNCTION(BlueprintCallable, Category = "LevelBuilder")
	FString GetLastReportPath() const { return LastReport; }

	/** 진행 표시·취소(에디터 메뉴). 매 폴링마다 부르고 true 를 돌려주면 자식 프로세스를 끝낸다 */
	TFunction<bool(const FString& Step, float Fraction)> OnProgress;

	/** 지정 경로 덮어쓰기(테스트용): GameUserSettings 백업 위치 */
	FString UserSettingsBackupDir() const;

protected:
	/** 자식 게임 프로세스 실행. 종료 코드(시간 초과·취소면 -1, bOutTimedOut) */
	virtual int32 LaunchGame(const FString& Params, float TimeoutSeconds, bool& bOutTimedOut);

private:
	struct FSequenceInfo
	{
		FString Path;
		FString Name;
		FString OpeningId;
		/** 여닫이 사례(Left·Top_Right·All …). 옛 이름이면 빈 값 */
		FString Case;
		double Duration = 0.0;
		TArray<TPair<FString, double>> Markers;
		/** 계획 openings[ID](카메라 면·키·대표 프레임·기준) */
		TSharedPtr<FJsonObject> Plan;
		/** 계획 openings[ID].cases[사례](시퀀스·부품·판정 상자). 없으면 null */
		TSharedPtr<FJsonObject> CasePlan;
	};

	bool Prepare(const FLevelBuilderTestOptions& Options, TArray<FSequenceInfo>& Out, FString& OutError);
	bool EnsureRecordPreset(const FLevelBuilderTestOptions& Options, FString& OutPresetPath, FString& OutError);
	TSharedPtr<FJsonObject> BenchOne(const FLevelBuilderTestOptions& Options, const FSequenceInfo& Seq);
	TSharedPtr<FJsonObject> RecordOne(const FLevelBuilderTestOptions& Options, const FSequenceInfo& Seq, const FString& Preset, bool& bOutJudgeOk);
	bool BackupUserSettings(FString& OutError);
	bool RestoreUserSettings();
	FString OutRoot(const FLevelBuilderTestOptions& Options) const;
	bool Progress(const FString& Step, float Fraction) const;
	int32 Finish(const FString& Mode, const FLevelBuilderTestOptions& Options, TSharedPtr<FJsonObject> Report, int32 Code);

	FString LastReport;
	bool bCancelled = false;
};
