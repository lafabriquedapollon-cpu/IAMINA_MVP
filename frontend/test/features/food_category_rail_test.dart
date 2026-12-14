import 'package:amina/core/data/meal_food_catalog.dart';
import 'package:amina/features/journal/widgets/food_category_rail.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets(
    'category rail exposes Morocco and Gulf shortcuts without losing All',
    (tester) async {
      MealFoodCategory? selected;
      await tester.pumpWidget(
        MaterialApp(
          locale: const Locale('fr'),
          localizationsDelegates: const <LocalizationsDelegate<dynamic>>[
            GlobalMaterialLocalizations.delegate,
            GlobalWidgetsLocalizations.delegate,
            GlobalCupertinoLocalizations.delegate,
          ],
          supportedLocales: const <Locale>[
            Locale('fr'),
            Locale('en'),
            Locale('ar'),
          ],
          home: Scaffold(
            body: FoodCategoryRail(
              selected: selected,
              onChanged: (value) => selected = value,
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('meal-category-all')), findsOneWidget);
      expect(
        find.byKey(const Key('meal-category-moroccanDish')),
        findsOneWidget,
      );

      await tester.drag(
        find.byKey(const Key('meal-category-rail')),
        const Offset(-500, 0),
      );
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('meal-category-gulfDish')), findsOneWidget);

      await tester.tap(find.byKey(const Key('meal-category-gulfDish')));
      expect(selected, MealFoodCategory.gulfDish);
    },
  );

  testWidgets('category rail localizes Arabic and stays RTL-compatible', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        locale: const Locale('ar'),
        localizationsDelegates: const <LocalizationsDelegate<dynamic>>[
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        supportedLocales: const <Locale>[
          Locale('fr'),
          Locale('en'),
          Locale('ar'),
        ],
        home: Scaffold(
          body: FoodCategoryRail(selected: null, onChanged: (_) {}),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final all = find.byKey(const Key('meal-category-all'));
    expect(Directionality.of(tester.element(all)), TextDirection.rtl);
    expect(find.text('الكل'), findsOneWidget);
    expect(find.text('أطباق مغربية'), findsOneWidget);
  });
  for (final language in ['fr', 'ar']) {
    for (final size in [
      const Size(390, 844),
      const Size(768, 1024),
      const Size(1280, 900),
    ]) {
      for (final scale in size.width == 390 ? [1.0, 2.0] : [1.0]) {
        testWidgets(
          'all category chips are keyboard reachable and visible ($language, $size, $scale)',
          (tester) async {
            tester.view.physicalSize = size;
            final semantics = tester.ensureSemantics();
            try {
              tester.view.devicePixelRatio = 1;
              addTearDown(tester.view.resetPhysicalSize);
              addTearDown(tester.view.resetDevicePixelRatio);
              final activated = <MealFoodCategory?>[];
              await tester.pumpWidget(
                MaterialApp(
                  locale: Locale(language),
                  localizationsDelegates: GlobalMaterialLocalizations.delegates,
                  supportedLocales: const [Locale('fr'), Locale('ar')],
                  builder: (context, child) => MediaQuery(
                    data: MediaQuery.of(
                      context,
                    ).copyWith(textScaler: TextScaler.linear(scale)),
                    child: child!,
                  ),
                  home: Scaffold(
                    body: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 20),
                      child: FoodCategoryRail(
                        selected: null,
                        onChanged: activated.add,
                      ),
                    ),
                  ),
                ),
              );
              await tester.pumpAndSettle();
              final categories = <MealFoodCategory?>[
                null,
                ...FoodCategoryRail.primaryCategories,
              ];
              final rail = find.byKey(const Key('meal-category-rail'));
              for (final category in categories) {
                await tester.sendKeyEvent(LogicalKeyboardKey.tab);
                await tester.pumpAndSettle();
                final chip = find.byKey(
                  Key('meal-category-${category?.name ?? 'all'}'),
                );
                final viewport = tester.getRect(rail);
                final rect = tester.getRect(chip);
                expect(rect.left, greaterThanOrEqualTo(viewport.left - 1));
                expect(rect.right, lessThanOrEqualTo(viewport.right + 1));
                expect(rect.height, greaterThanOrEqualTo(48));
                final labelFinder = find.byKey(
                  Key('meal-category-label-${category?.name ?? 'all'}'),
                );
                final labelRect = tester.getRect(labelFinder);
                expect(rect.contains(labelRect.topLeft), isTrue);
                expect(labelRect.right, lessThanOrEqualTo(rect.right + 1));
                expect(labelRect.bottom, lessThanOrEqualTo(rect.bottom + 1));
                expect(tester.takeException(), isNull);
                final label = tester
                    .widget<Text>(
                      find.byKey(
                        Key('meal-category-label-${category?.name ?? 'all'}'),
                      ),
                    )
                    .data!;
                expect(find.bySemanticsLabel(label), findsOneWidget);

                await tester.sendKeyEvent(LogicalKeyboardKey.enter);
                await tester.pumpAndSettle();
                expect(activated.last, category);
              }
              expect(activated, categories);
              await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
              await tester.sendKeyEvent(LogicalKeyboardKey.tab);
              await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
              await tester.pumpAndSettle();
              await tester.sendKeyEvent(LogicalKeyboardKey.space);
              await tester.pumpAndSettle();
              expect(activated.last, categories[categories.length - 2]);
            } finally {
              semantics.dispose();
            }
          },
        );
      }
    }
  }
}
