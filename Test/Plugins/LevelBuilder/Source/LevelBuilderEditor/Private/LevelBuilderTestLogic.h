#pragma once

#include "CoreMinimal.h"

/**
 * 테스트 실행기의 순수 로직(자동화 테스트 대상): 마커 구간, CSV 집계, 화소 판정, 자세 판정, 명령행 값 검증.
 * 프로세스·에셋에 기대지 않는다.
 */
namespace LevelBuilderTestLogic
{
	struct FMarker
	{
		FString Name;
		double Seconds = 0.0;
	};

	struct FSegment
	{
		FString Name;
		double Start = 0.0;
		double End = 0.0;
	};

	struct FSegmentStats
	{
		FString Name;
		int32 Frames = 0;
		double FpsMean = 0.0;
		double FrameMs = 0.0;
		double GpuMs = 0.0;
	};

	/** 마커(시각 순으로 정렬) → 구간 [마커 i, 마커 i+1), 마지막은 End 까지 */
	TArray<FSegment> SegmentsFromMarkers(TArray<FMarker> Markers, double End);

	/** 구간 가운데 시각 */
	inline double Middle(const FSegment& S) { return (S.Start + S.End) / 2.0; }

	/**
	 * CSV 프로파일러 출력 → 구간별 FPS·GPU 시간. 프레임 시각은 기록 시작부터 FrameTime 누적.
	 * 끝에 [HasHeaderRowAtEnd] 가 있으면 그 앞 줄이 머리다. Skip 에 든 구간 이름은 뺀다.
	 */
	bool AggregateCsv(const FString& CsvText, const TArray<FSegment>& Segments, const TArray<FString>& Skip,
		TArray<FSegmentStats>& Out, FString& OutError);

	/** 두 이미지의 평균 절대 화소 차이(0~255, RGB 평균). Uv 는 [u0,v0,u1,v1](0~1)로 자른 영역 */
	double MeanAbsDiff(const TArray<FColor>& A, const TArray<FColor>& B, int32 Width, int32 Height, const FVector4& Uv);

	/** 분홍(R>G+60 이고 B>G+40)·초록(G>R+60 이고 G>B+60) 색 점 화소 수 */
	int32 CountColorDots(const TArray<FColor>& Pixels);

	/** 자식 프로세스 명령행 값 검증: 비었거나 " · \r · \n 이 있거나 \ 로 끝나면 거부 */
	bool IsSafeArg(const FString& Value, FString& OutError);

	/** 따옴표로 감싼 값(IsSafeArg 를 통과한 값만) */
	FString Quote(const FString& Value);

	/** 출력 폴더 검증: 비었거나 드라이브 루트면 거부 */
	bool IsSafeOutDir(const FString& Dir, FString& OutError);

	/**
	 * 시퀀스 경로 → 시퀀스 이름(LS_…). 여닫이 시퀀스(LS_<Asset>_Bench_Open_<ID>_<사례>)면
	 * `_Bench_Open_` 뒤 첫 `_` 앞이 개구부 id, 나머지가 사례(개구부 id 에는 `_` 가 없다). 사례가 없는 옛 이름은 사례가 빈 값
	 */
	FString SequenceName(const FString& Path);
	FString OpeningIdOf(const FString& SequenceName);
	FString OpeningCaseOf(const FString& SequenceName);

	/** 영상 이름: 여닫이 open_<ID>_<사례>(사례가 없으면 open_<ID>), 회전 <방>_turn */
	FString VideoName(const FString& SequenceName);

	/** 여닫이 카메라(면) 이름 = 시퀀스 카메라 바인딩 이름 = MRQ {camera_name}: push(카메라 컷, 화면 좌우 = 부품 이름 좌우)·pull */
	TArray<FString> OpeningCameras();

	/** 여닫이 카메라별 영상 이름: <영상 이름>_<카메라> */
	FString CameraVideoName(const FString& SequenceName, const FString& Camera);

	/**
	 * 여닫이 움직임 차이: max(닫힘 대 여는 중, 닫힘 대 열림). 둘 다 없으면(음수) -1.
	 * 미닫이 동시 열기는 끝까지 열면 두 짝이 자리를 바꿔 열림이 닫힘과 비슷하므로 여는 중(가운데에서 겹친 순간)도 본다
	 */
	double MovementDiff(double ClosedVsOpening, double ClosedVsOpen);

	/** 구동 액터 자세 사건 한 줄(로그 표지 LEVELBUILDER_DRIVER_POSE) */
	struct FPoseEvent
	{
		FString Event;
		int32 Cycle = 0;
		FString Part;
		double DLocCm = 0.0;
		double DRotDeg = 0.0;
	};

	/** 자세 판정 허용치: 복귀·안 움직인 부품은 ≤ Tol, 사례 부품의 열림은 ≥ OpenMin(cm 또는 도 하나) */
	struct FPoseTolerance
	{
		int32 Cycles = 1;
		double TolCm = 0.1;
		double TolDeg = 0.1;
		double OpenMinCm = 1.0;
		double OpenMinDeg = 1.0;
	};

	/** 부품별 최대 차이(주기 전체) */
	struct FPartPoseMax
	{
		double OpenCm = 0.0;
		double OpenDeg = 0.0;
		double ReturnCm = 0.0;
		double ReturnDeg = 0.0;
	};

	struct FPoseJudgement
	{
		bool bOk = false;
		TArray<FString> Reasons;
		TMap<FString, FPartPoseMax> Parts;
		int32 Cycles = 0;
	};

	/** 로그 텍스트 → 그 태그의 자세 사건(시각 순). 키가 빠졌거나 숫자가 아닌 줄은 건너뛴다 */
	TArray<FPoseEvent> ParseDriverPoseLines(const FString& LogText, const FString& Tag);

	/**
	 * 자세 판정: 주기마다 open·return 사건에 움직이는 부품 전체(MovingParts)가 빠짐없이 있어야 하고, return 은 모든 부품이
	 * ≤ Tol, open 은 사례 부품(CaseParts)이 ≥ OpenMin(cm 또는 도), 나머지 부품이 ≤ Tol. missing·사건 없음·주기 부족은 실패
	 */
	FPoseJudgement JudgePoses(const TArray<FPoseEvent>& Events, const TArray<FString>& MovingParts, const TArray<FString>& CaseParts,
		const FPoseTolerance& Tol);

	/** PNG 파일 읽기(BGRA8 → FColor) */
	bool LoadPng(const FString& Path, TArray<FColor>& Out, int32& OutWidth, int32& OutHeight);
}
