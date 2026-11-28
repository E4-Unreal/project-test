#pragma once

#include "CoreMinimal.h"

class AActor;
class UWorld;

/**
 * 자동화 테스트용 게임 월드(맵 없음). 만들 때 BeginPlay 까지 마쳐서, 그 뒤 스폰한 액터는 BeginPlay·틱을 받는다.
 * 엔진 CQTest 의 FActorTestSpawner 와 같은 순서로 만들고 지운다.
 */
class LEVELBUILDERTESTTOOLS_API FLevelBuilderTestWorld
{
public:
	FLevelBuilderTestWorld();
	~FLevelBuilderTestWorld();

	FLevelBuilderTestWorld(const FLevelBuilderTestWorld&) = delete;
	FLevelBuilderTestWorld& operator=(const FLevelBuilderTestWorld&) = delete;

	UWorld* Get() const { return World; }

	/** 월드를 Dt 초 한 번 틱한다 */
	void Tick(float DeltaSeconds) const;

	/** 클래스의 액터를 원점에 스폰한다. 실패하면 nullptr */
	AActor* Spawn(UClass* ActorClass) const;

private:
	UWorld* World = nullptr;
};
