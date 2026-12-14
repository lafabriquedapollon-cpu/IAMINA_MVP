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
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) =>
        _buildRail(context, constraints.maxWidth),
  );

  Widget _buildRail(BuildContext context, double railWidth) {
    final locale = Localizations.localeOf(context);
    final dark = AminaTheme.isDark(context);
    final accent = dark ? AminaTheme.teal400 : AminaTheme.teal700;
    final selectedText = dark ? AminaTheme.ink900 : Colors.white;
    final inherited = DefaultTextStyle.of(context).style;
    final scaler = MediaQuery.textScalerOf(context);
    // The horizontally scrollable rail does not truncate a full chip label.
    // Measure text at the actual locale and scale before fixing its height.
    Size measureText(
      String value,
      double size,
      FontWeight weight, {
      bool pictogram = false,
      double maxWidth = double.infinity,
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
      )..layout(maxWidth: maxWidth);
      final measured = painter.size;
      painter.dispose();
      return measured;
    }

    // A focused chip must fit the viewport, including at 200% text scale.
    // Measure the same wrapped label in both weights; preserve full text and
    // increase the rail height rather than shrinking or clipping the label.
    var contentHeight = 0.0;
    for (final category in <MealFoodCategory?>[null, ...primaryCategories]) {
      final visual = category == null ? '✦' : _visual(category);
      final label = category == null
          ? _allLabel(locale)
          : mealFoodCategoryLabel(category, locale);
      final iconSize = measureText(
        visual,
        15,
        inherited.fontWeight ?? FontWeight.w400,
        pictogram: true,
      );
      final labelWidth = math.max(1.0, railWidth - 26 - 7 - iconSize.width - 2);
      contentHeight = math.max(contentHeight, iconSize.height);
      for (final weight in [FontWeight.w600, FontWeight.w700]) {
        contentHeight = math.max(
          contentHeight,
          measureText(label, 12, weight, maxWidth: labelWidth).height,
        );
      }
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
                  child: ConstrainedBox(
                    constraints: BoxConstraints(maxWidth: railWidth),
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
                        final visual = category == null
                            ? '✦'
                            : _visual(category);

                        return Semantics(
                          button: true,
                          selected: active,
                          child: Material(
                            color: active
                                ? accent
                                : AminaTheme.surface(context),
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
                                    Flexible(
                                      child: Text(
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
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
