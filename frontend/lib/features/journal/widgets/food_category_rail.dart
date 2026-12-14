import 'dart:math' as math;

import 'package:flutter/material.dart';

import '../../../core/data/meal_food_catalog.dart';
import '../../../core/theme/app_theme.dart';

class FoodCategoryRail extends StatelessWidget {
  final MealFoodCategory? selected;
  final bool allSelected;
  final ValueChanged<MealFoodCategory?> onChanged;

  const FoodCategoryRail({
    super.key,
    required this.selected,
    this.allSelected = false,
    required this.onChanged,
  });

  static const List<MealFoodCategory> primaryCategories = <MealFoodCategory>[
    MealFoodCategory.moroccanDish,
    MealFoodCategory.gulfDish,
    MealFoodCategory.breadGrain,
    MealFoodCategory.meatPoultry,
    MealFoodCategory.fishSeafood,
    MealFoodCategory.egg,
    MealFoodCategory.dairy,
    MealFoodCategory.legume,
    MealFoodCategory.vegetable,
    MealFoodCategory.fruit,
    MealFoodCategory.nutSeed,
    MealFoodCategory.drink,
    MealFoodCategory.sweetDessert,
    MealFoodCategory.snackFastFood,
    MealFoodCategory.soup,
  ];

  String _allLabel(Locale locale) => switch (locale.languageCode) {
    'ar' => 'الكل',
    'en' => 'All',
    _ => 'Tous',
  };

  String _visual(MealFoodCategory category) => switch (category) {
    MealFoodCategory.moroccanDish => '🇲🇦',
    MealFoodCategory.gulfDish => '🌙',
    MealFoodCategory.breadGrain => '🌾',
    MealFoodCategory.meatPoultry => '🍗',
    MealFoodCategory.fishSeafood => '🐟',
    MealFoodCategory.egg => '🥚',
    MealFoodCategory.dairy => '🥛',
    MealFoodCategory.legume => '🫘',
    MealFoodCategory.vegetable => '🥦',
    MealFoodCategory.fruit => '🍎',
    MealFoodCategory.nutSeed => '🌰',
    MealFoodCategory.fatSauce => '🫒',
    MealFoodCategory.drink => '🥤',
    MealFoodCategory.sweetDessert => '🍰',
    MealFoodCategory.snackFastFood => '🥪',
    MealFoodCategory.saladMeal => '🥗',
    MealFoodCategory.soup => '🥣',
    MealFoodCategory.other => '🍽️',
  };

  @override
  Widget build(BuildContext context) {
    final locale = Localizations.localeOf(context);
    final dark = AminaTheme.isDark(context);
    final accent = dark ? AminaTheme.teal400 : AminaTheme.teal700;
    final selectedText = dark ? AminaTheme.ink900 : Colors.white;
    final inherited = DefaultTextStyle.of(context).style;
    final scaler = MediaQuery.textScalerOf(context);
    // The horizontally scrollable rail does not truncate a full chip label.
    // Measure text at the actual locale and scale before fixing its height.
    double textHeight(
      String value,
      double size,
      FontWeight weight, {
      bool pictogram = false,
    }) {
      final painter = TextPainter(
        text: TextSpan(
          text: value,
          style: inherited.merge(
            TextStyle(
              fontSize: size,
              fontWeight: weight,
              fontFamilyFallback: pictogram ? kMealVisualFontFallbacks : null,
            ),
          ),
        ),
        textDirection: Directionality.of(context),
        textScaler: scaler,
        locale: locale,
      )..layout();
      final height = painter.height;
      painter.dispose();
      return height;
    }

    var contentHeight = math.max(
      textHeight(_allLabel(locale), 12, FontWeight.w700),
      textHeight(
        '✦',
        15,
        inherited.fontWeight ?? FontWeight.w400,
        pictogram: true,
      ),
    );
    for (final category in primaryCategories) {
      contentHeight = math.max(
        contentHeight,
        math.max(
          textHeight(
            mealFoodCategoryLabel(category, locale),
            12,
            FontWeight.w700,
          ),
          textHeight(
            _visual(category),
            15,
            inherited.fontWeight ?? FontWeight.w400,
            pictogram: true,
          ),
        ),
      );
    }
    final railHeight = math.max(48.0, contentHeight + 12).ceilToDouble();

    return SizedBox(
      height: railHeight,
      child: SingleChildScrollView(
        key: const Key('meal-category-rail'),
        scrollDirection: Axis.horizontal,
        child: FocusTraversalGroup(
          policy: OrderedTraversalPolicy(),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (
                var index = 0;
                index <= primaryCategories.length;
                index++
              ) ...[
                if (index > 0) const SizedBox(width: 8),
                FocusTraversalOrder(
                  order: NumericFocusOrder(index.toDouble()),
                  child: Builder(
                    builder: (context) {
                      final category = index == 0
                          ? null
                          : primaryCategories[index - 1];
                      final active = category == null
                          ? (allSelected || selected == null)
                          : selected == category;
                      final label = category == null
                          ? _allLabel(locale)
                          : mealFoodCategoryLabel(category, locale);
                      final visual = category == null ? '✦' : _visual(category);

                      return Semantics(
                        button: true,
                        selected: active,
                        child: Material(
                          color: active ? accent : AminaTheme.surface(context),
                          shape: StadiumBorder(
                            side: BorderSide(
                              color: active
                                  ? accent
                                  : AminaTheme.divider(context),
                            ),
                          ),
                          clipBehavior: Clip.antiAlias,
                          child: InkWell(
                            key: Key(
                              category == null
                                  ? 'meal-category-all'
                                  : 'meal-category-${category.name}',
                            ),
                            onFocusChange: (focused) {
                              if (focused) {
                                // Keep the entire focused chip visible in both LTR and RTL.
                                // The rail is bounded (16 items), so every chip is mounted.
                                Scrollable.ensureVisible(
                                  context,
                                  alignment: 0.5,
                                );
                              }
                            },
                            onTap: () => onChanged(category),
                            child: Padding(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 13,
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: <Widget>[
                                  ExcludeSemantics(
                                    child: Text(
                                      visual,
                                      style: const TextStyle(
                                        fontSize: 15,
                                        fontFamilyFallback:
                                            kMealVisualFontFallbacks,
                                      ),
                                    ),
                                  ),
                                  const SizedBox(width: 7),
                                  Text(
                                    label,
                                    key: Key(
                                      'meal-category-label-${category?.name ?? 'all'}',
                                    ),
                                    style: TextStyle(
                                      color: active
                                          ? selectedText
                                          : AminaTheme.textPrimary(context),
                                      fontSize: 12,
                                      fontWeight: active
                                          ? FontWeight.w700
                                          : FontWeight.w600,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      );
                    },
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
