#pragma once

#include "Commandlets/Commandlet.h"
#include "CoreMinimal.h"
#include "LevelBuilderTestCommandlet.generated.h"

/**
 * 헤드리스 테스트 실행기:
 * UnrealEditor-Cmd <uproject> -run=LevelBuilderTest -mode=bench|record|all -map=<벤치 맵> [-plan=<bench_plan.json>]
 *   [-sequences=<경로,경로>] [-filter=Turn|Open] [-out=<폴더>] [-resx=1920 -resy=1080 -fps=30 -timeout=900]
 * -map 이 없으면 -plan 의 map 을 쓴다. 종료 코드: 0 성공, 1 실행 실패, 2 판정 실패.
 */
UCLASS()
class ULevelBuilderTestCommandlet : public UCommandlet
{
	GENERATED_BODY()

public:
	ULevelBuilderTestCommandlet();
	virtual int32 Main(const FString& Params) override;
};
