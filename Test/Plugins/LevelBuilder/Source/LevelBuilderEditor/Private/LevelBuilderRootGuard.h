#pragma once

#include "UObject/Object.h"

/**
 * 빌드 동안 빌더 객체를 GC 에서 지킨다. 맵을 새로 열면(NewBlankMap·SaveMap) GC 가 돌아,
 * 아무도 붙잡지 않은 빌더(Python new_object·테스트 NewObject)가 빌드 도중 수거될 수 있다.
 */
class FLevelBuilderRootGuard
{
public:
	explicit FLevelBuilderRootGuard(UObject* InObject)
		: Object(InObject), bAdded(InObject && !InObject->IsRooted())
	{
		if (bAdded)
		{
			Object->AddToRoot();
		}
	}

	~FLevelBuilderRootGuard()
	{
		if (bAdded)
		{
			Object->RemoveFromRoot();
		}
	}

	FLevelBuilderRootGuard(const FLevelBuilderRootGuard&) = delete;
	FLevelBuilderRootGuard& operator=(const FLevelBuilderRootGuard&) = delete;

private:
	UObject* Object;
	bool bAdded;
};
