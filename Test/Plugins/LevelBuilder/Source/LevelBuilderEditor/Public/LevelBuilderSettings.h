#pragma once

#include "CoreMinimal.h"
#include "Engine/DeveloperSettings.h"
#include "LevelBuilderSettings.generated.h"

/**
 * 프로젝트 설정 > Plugins > Level Builder. 문·창 BP 의 부모 클래스와 붙일 구현 컴포넌트의 기본값이다.
 * 우선순위: BP 설명(명세)의 값 → 이 설정.
 */
UCLASS(Config = Editor, DefaultConfig, meta = (DisplayName = "Level Builder"))
class LEVELBUILDEREDITOR_API ULevelBuilderSettings : public UDeveloperSettings
{
	GENERATED_BODY()

public:
	ULevelBuilderSettings();

	virtual FName GetCategoryName() const override { return TEXT("Plugins"); }

	UPROPERTY(Config, EditAnywhere, Category = "Classes")
	TSoftClassPtr<AActor> DoorParentClass;

	UPROPERTY(Config, EditAnywhere, Category = "Classes")
	TSoftClassPtr<AActor> WindowParentClass;

	/** 문·창 BP 에 붙일 계약 구현 컴포넌트. 비우면 붙이지 않는다(부모 액터가 계약을 구현하는 게임) */
	UPROPERTY(Config, EditAnywhere, Category = "Classes")
	TSoftClassPtr<UActorComponent> OpeningComponentClass;
};
