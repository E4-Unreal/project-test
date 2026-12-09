#include "LevelBuilderTestLogic.h"

#include "IImageWrapper.h"
#include "IImageWrapperModule.h"
#include "Misc/FileHelper.h"
#include "Misc/PackageName.h"
#include "Misc/Paths.h"
#include "Modules/ModuleManager.h"

namespace LevelBuilderTestLogic
{
	TArray<FSegment> SegmentsFromMarkers(TArray<FMarker> Markers, double End)
	{
		Markers.StableSort([](const FMarker& A, const FMarker& B) { return A.Seconds < B.Seconds; });
		TArray<FSegment> Out;
		for (int32 i = 0; i < Markers.Num(); ++i)
		{
			const double Next = i + 1 < Markers.Num() ? Markers[i + 1].Seconds : End;
			if (Next > Markers[i].Seconds)
			{
				Out.Add({Markers[i].Name, Markers[i].Seconds, Next});
			}
		}
		return Out;
	}

	namespace
	{
		TArray<FString> SplitCsvLine(const FString& Line)
		{
			TArray<FString> Cells;
			Line.ParseIntoArray(Cells, TEXT(","), false);
			for (FString& C : Cells)
			{
				C.TrimStartAndEndInline();
			}
			return Cells;
		}
	}

	bool AggregateCsv(const FString& CsvText, const TArray<FSegment>& Segments, const TArray<FString>& Skip,
		TArray<FSegmentStats>& Out, FString& OutError)
	{
		TArray<FString> Lines;
		CsvText.ParseIntoArrayLines(Lines, true);
		if (Lines.Num() < 2)
		{
			OutError = TEXT("CSV has no frames");
			return false;
		}
		TArray<FString> Header;
		int32 First = 1;
		int32 Last = Lines.Num();
		if (Lines.Last().StartsWith(TEXT("[HasHeaderRowAtEnd]")))
		{
			Header = SplitCsvLine(Lines[Lines.Num() - 2]);
			Last = Lines.Num() - 2;
		}
		else
		{
			Header = SplitCsvLine(Lines[0]);
		}
		const int32 FrameCol = Header.IndexOfByKey(TEXT("FrameTime"));
		const int32 GpuCol = Header.IndexOfByKey(TEXT("GPUTime"));
		if (FrameCol == INDEX_NONE)
		{
			OutError = TEXT("CSV has no FrameTime column");
			return false;
		}
		struct FAcc
		{
			int32 N = 0;
			double Frame = 0.0;
			int32 GpuN = 0;
			double Gpu = 0.0;
		};
		TArray<FAcc> Acc;
		Acc.SetNum(Segments.Num());
		double T = 0.0;
		for (int32 i = First; i < Last; ++i)
		{
			const TArray<FString> Cells = SplitCsvLine(Lines[i]);
			if (!Cells.IsValidIndex(FrameCol) || Cells[FrameCol].IsEmpty() || !Cells[FrameCol].IsNumeric())
			{
				continue;
			}
			const double FrameMs = FCString::Atod(*Cells[FrameCol]);
			T += FrameMs / 1000.0;
			for (int32 s = 0; s < Segments.Num(); ++s)
			{
				if (T >= Segments[s].Start && T < Segments[s].End)
				{
					Acc[s].N += 1;
					Acc[s].Frame += FrameMs;
					if (Cells.IsValidIndex(GpuCol) && Cells[GpuCol].IsNumeric())
					{
						Acc[s].GpuN += 1;
						Acc[s].Gpu += FCString::Atod(*Cells[GpuCol]);
					}
					break;
				}
			}
		}
		for (int32 s = 0; s < Segments.Num(); ++s)
		{
			if (Skip.Contains(Segments[s].Name))
			{
				continue;
			}
			FSegmentStats Row;
			Row.Name = Segments[s].Name;
			Row.Frames = Acc[s].N;
			if (Acc[s].N > 0)
			{
				Row.FrameMs = Acc[s].Frame / Acc[s].N;
				Row.FpsMean = 1000.0 / Row.FrameMs;
			}
			if (Acc[s].GpuN > 0)
			{
				Row.GpuMs = Acc[s].Gpu / Acc[s].GpuN;
			}
			Out.Add(Row);
		}
		return true;
	}

	double MeanAbsDiff(const TArray<FColor>& A, const TArray<FColor>& B, int32 Width, int32 Height, const FVector4& Uv)
	{
		if (A.Num() != B.Num() || A.Num() != Width * Height || Width <= 0 || Height <= 0)
		{
			return -1.0;
		}
		const int32 X0 = FMath::Clamp(FMath::FloorToInt(Uv.X * Width), 0, Width - 1);
		const int32 Y0 = FMath::Clamp(FMath::FloorToInt(Uv.Y * Height), 0, Height - 1);
		const int32 X1 = FMath::Clamp(FMath::CeilToInt(Uv.Z * Width), X0 + 1, Width);
		const int32 Y1 = FMath::Clamp(FMath::CeilToInt(Uv.W * Height), Y0 + 1, Height);
		double Sum = 0.0;
		int64 Count = 0;
		for (int32 y = Y0; y < Y1; ++y)
		{
			for (int32 x = X0; x < X1; ++x)
			{
				const FColor& P = A[y * Width + x];
				const FColor& Q = B[y * Width + x];
				Sum += FMath::Abs(P.R - Q.R) + FMath::Abs(P.G - Q.G) + FMath::Abs(P.B - Q.B);
				++Count;
			}
		}
		return Count > 0 ? Sum / (3.0 * Count) : -1.0;
	}

	int32 CountColorDots(const TArray<FColor>& Pixels)
	{
		int32 N = 0;
		for (const FColor& P : Pixels)
		{
			const int32 R = P.R, G = P.G, B = P.B;
			const bool bPink = R > G + 60 && B > G + 40;
			const bool bGreen = G > R + 60 && G > B + 60;
			N += (bPink || bGreen) ? 1 : 0;
		}
		return N;
	}

	bool IsSafeArg(const FString& Value, FString& OutError)
	{
		if (Value.IsEmpty())
		{
			OutError = TEXT("empty command line value");
			return false;
		}
		int32 Index = INDEX_NONE;
		if (Value.FindChar(TEXT('"'), Index) || Value.FindChar(TEXT('\r'), Index) || Value.FindChar(TEXT('\n'), Index))
		{
			OutError = FString::Printf(TEXT("command line value has a quote or newline: %s"), *Value);
			return false;
		}
		if (Value.EndsWith(TEXT("\\")))
		{
			OutError = FString::Printf(TEXT("command line value ends with a backslash: %s"), *Value);
			return false;
		}
		return true;
	}

	FString Quote(const FString& Value)
	{
		return TEXT("\"") + Value + TEXT("\"");
	}

	bool IsSafeOutDir(const FString& Dir, FString& OutError)
	{
		FString Full = FPaths::ConvertRelativePathToFull(Dir);
		FPaths::NormalizeDirectoryName(Full);
		if (Dir.TrimStartAndEnd().IsEmpty() || Full.Len() <= 3 || FPaths::IsDrive(Full))
		{
			OutError = FString::Printf(TEXT("output folder '%s' is empty or a drive root"), *Dir);
			return false;
		}
		return true;
	}

	FString SequenceName(const FString& Path)
	{
		FString Name = FPackageName::ObjectPathToObjectName(Path);
		if (Name.IsEmpty() || Name == Path)
		{
			Name = FPaths::GetBaseFilename(Path);
		}
		return Name;
	}

	namespace
	{
		const TCHAR* OpenMarker = TEXT("_Bench_Open_");

		/** 여닫이 시퀀스면 마커 뒤(ID_사례), 아니면 빈 값 */
		FString OpeningTail(const FString& SequenceName)
		{
			const int32 At = SequenceName.Find(OpenMarker);
			return At == INDEX_NONE ? FString() : SequenceName.Mid(At + FCString::Strlen(OpenMarker));
		}
	}

	FString OpeningIdOf(const FString& SequenceName)
	{
		const FString Tail = OpeningTail(SequenceName);
		int32 Sep = INDEX_NONE;
		return Tail.FindChar(TEXT('_'), Sep) ? Tail.Left(Sep) : Tail;
	}

	FString OpeningCaseOf(const FString& SequenceName)
	{
		const FString Tail = OpeningTail(SequenceName);
		int32 Sep = INDEX_NONE;
		return Tail.FindChar(TEXT('_'), Sep) ? Tail.Mid(Sep + 1) : FString();
	}

	double MovementDiff(double ClosedVsOpening, double ClosedVsOpen)
	{
		const double Best = FMath::Max(ClosedVsOpening, ClosedVsOpen);
		return Best < 0.0 ? -1.0 : Best;
	}

	FString VideoName(const FString& SequenceName)
	{
		const FString Opening = OpeningIdOf(SequenceName);
		if (!Opening.IsEmpty())
		{
			const FString Case = OpeningCaseOf(SequenceName);
			return TEXT("open_") + Opening + (Case.IsEmpty() ? FString() : TEXT("_") + Case);
		}
		const int32 At = SequenceName.Find(TEXT("_Bench_"));
		return (At == INDEX_NONE ? SequenceName : SequenceName.Mid(At + 7)) + TEXT("_turn");
	}

	TArray<FPoseEvent> ParseDriverPoseLines(const FString& LogText, const FString& Tag)
	{
		static const FString Marker = TEXT("LEVELBUILDER_DRIVER_POSE ");
		TArray<FString> Lines;
		LogText.ParseIntoArrayLines(Lines);
		TArray<FPoseEvent> Out;
		for (const FString& Line : Lines)
		{
			const int32 At = Line.Find(Marker, ESearchCase::CaseSensitive);
			if (At == INDEX_NONE)
			{
				continue;
			}
			TArray<FString> Tokens;
			Line.Mid(At + Marker.Len()).ParseIntoArrayWS(Tokens);
			TMap<FString, FString> Kv;
			for (const FString& T : Tokens)
			{
				FString K, V;
				if (T.Split(TEXT("="), &K, &V))
				{
					Kv.Add(K, V);
				}
			}
			const FString* Event = Kv.Find(TEXT("event"));
			const FString* Cycle = Kv.Find(TEXT("cycle"));
			const FString* LineTag = Kv.Find(TEXT("tag"));
			const FString* Part = Kv.Find(TEXT("part"));
			const FString* Loc = Kv.Find(TEXT("dloc_cm"));
			const FString* Rot = Kv.Find(TEXT("drot_deg"));
			if (!Event || !Cycle || !LineTag || !Part || !Loc || !Rot || *LineTag != Tag || !Cycle->IsNumeric() || !Loc->IsNumeric()
				|| !Rot->IsNumeric())
			{
				continue;
			}
			Out.Add({*Event, FCString::Atoi(**Cycle), *Part, FCString::Atod(**Loc), FCString::Atod(**Rot)});
		}
		return Out;
	}

	FPoseJudgement JudgePoses(const TArray<FPoseEvent>& Events, const TArray<FString>& MovingParts, const TArray<FString>& CaseParts,
		const FPoseTolerance& Tol)
	{
		FPoseJudgement J;
		for (const FString& P : MovingParts)
		{
			J.Parts.Add(P);
		}
		if (Events.IsEmpty())
		{
			J.Reasons.Add(TEXT("no pose events (driver log LEVELBUILDER_DRIVER_POSE)"));
		}
		for (const FPoseEvent& E : Events)
		{
			if (E.Event == TEXT("missing"))
			{
				J.Reasons.Add(FString::Printf(TEXT("part %s component missing"), *E.Part));
			}
			J.Cycles = FMath::Max(J.Cycles, E.Cycle);
		}
		if (J.Cycles < Tol.Cycles)
		{
			J.Reasons.Add(FString::Printf(TEXT("cycles %d < %d"), J.Cycles, Tol.Cycles));
		}
		for (int32 Cycle = 1; Cycle <= J.Cycles; ++Cycle)
		{
			for (const TCHAR* Kind : {TEXT("open"), TEXT("return")})
			{
				const bool bOpen = FCString::Strcmp(Kind, TEXT("open")) == 0;
				for (const FString& P : MovingParts)
				{
					const FPoseEvent* E = Events.FindByPredicate(
						[&](const FPoseEvent& X) { return X.Cycle == Cycle && X.Part == P && X.Event == Kind; });
					if (!E)
					{
						J.Reasons.Add(FString::Printf(TEXT("cycle %d: no %s event for %s"), Cycle, Kind, *P));
						continue;
					}
					FPartPoseMax& M = J.Parts.FindOrAdd(P);
					(bOpen ? M.OpenCm : M.ReturnCm) = FMath::Max(bOpen ? M.OpenCm : M.ReturnCm, E->DLocCm);
					(bOpen ? M.OpenDeg : M.ReturnDeg) = FMath::Max(bOpen ? M.OpenDeg : M.ReturnDeg, E->DRotDeg);
					const bool bMustMove = bOpen && CaseParts.Contains(P);
					if (bMustMove && E->DLocCm < Tol.OpenMinCm && E->DRotDeg < Tol.OpenMinDeg)
					{
						J.Reasons.Add(FString::Printf(TEXT("cycle %d: %s did not open (%.3f cm, %.3f deg)"), Cycle, *P, E->DLocCm, E->DRotDeg));
					}
					else if (!bMustMove && (E->DLocCm > Tol.TolCm || E->DRotDeg > Tol.TolDeg))
					{
						J.Reasons.Add(FString::Printf(TEXT("cycle %d: %s %s off by %.3f cm, %.3f deg"), Cycle, *P,
							bOpen ? TEXT("moved while not opened") : TEXT("did not return"), E->DLocCm, E->DRotDeg));
					}
				}
			}
		}
		J.bOk = J.Reasons.IsEmpty();
		return J;
	}

	TArray<FString> OpeningCameras()
	{
		return {TEXT("push"), TEXT("pull")};
	}

	FString CameraVideoName(const FString& SequenceName, const FString& Camera)
	{
		return VideoName(SequenceName) + TEXT("_") + Camera;
	}

	bool LoadPng(const FString& Path, TArray<FColor>& Out, int32& OutWidth, int32& OutHeight)
	{
		TArray<uint8> Bytes;
		if (!FFileHelper::LoadFileToArray(Bytes, *Path))
		{
			return false;
		}
		IImageWrapperModule& Module = FModuleManager::LoadModuleChecked<IImageWrapperModule>(TEXT("ImageWrapper"));
		TSharedPtr<IImageWrapper> Wrapper = Module.CreateImageWrapper(EImageFormat::PNG);
		TArray<uint8> Raw;
		if (!Wrapper.IsValid() || !Wrapper->SetCompressed(Bytes.GetData(), Bytes.Num())
			|| !Wrapper->GetRaw(ERGBFormat::BGRA, 8, Raw))
		{
			return false;
		}
		OutWidth = Wrapper->GetWidth();
		OutHeight = Wrapper->GetHeight();
		Out.SetNumUninitialized(OutWidth * OutHeight);
		FMemory::Memcpy(Out.GetData(), Raw.GetData(), Raw.Num());
		return true;
	}
}
