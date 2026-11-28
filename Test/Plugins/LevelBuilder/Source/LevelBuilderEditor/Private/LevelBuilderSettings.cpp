#include "LevelBuilderSettings.h"

#include "GameFramework/Actor.h"
#include "LevelBuilderOpeningComponent.h"

ULevelBuilderSettings::ULevelBuilderSettings()
{
	DoorParentClass = AActor::StaticClass();
	WindowParentClass = AActor::StaticClass();
	OpeningComponentClass = ULevelBuilderOpeningComponent::StaticClass();
}
