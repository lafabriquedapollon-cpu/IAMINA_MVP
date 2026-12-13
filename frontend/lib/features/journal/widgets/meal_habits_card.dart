import 'dart:async';

import 'package:flutter/material.dart';

import '../../../core/data/meal_food_catalog.dart';
import '../../../core/theme/app_theme.dart';
import '../../../services/meal_habits_controller.dart';

class MealHabitsCard extends StatelessWidget {
  const MealHabitsCard({
    super.key,
    required this.controller,
    required this.locale,
    required this.onSelected,
  });

  final MealHabitsController controller;
  final Locale locale;
  final ValueChanged<String> onSelected;

  String _tr(String fr, String en, String ar) => switch (locale.languageCode) {
    'ar' => ar,
    'en' => en,
    _ => fr,
  };

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (context, _) {
      if (!controller.visible) return const SizedBox.shrink();
      final phase = controller.phase;
      final on = phase == MealHabitsPhase.on;
      final stopping = phase == MealHabitsPhase.stopping;
      final unconfirmed = phase == MealHabitsPhase.stopUnconfirmed;
      final checking = phase == MealHabitsPhase.checking;
      final enabling = phase == MealHabitsPhase.enabling;
      final unavailable = phase == MealHabitsPhase.unavailable;
      final preparing = phase == MealHabitsPhase.preparing;
      final status = switch (phase) {
        MealHabitsPhase.on => _tr('Activées', 'On', 'مفعّلة'),
        MealHabitsPhase.off => _tr('Désactivées', 'Off', 'متوقفة'),
        MealHabitsPhase.stopping => _tr('Arrêt en cours…', 'Stopping…', 'جارٍ الإيقاف…'),
        MealHabitsPhase.stopUnconfirmed => _tr('Arrêt non confirmé', 'Stop not confirmed', 'الإيقاف غير مؤكد'),
        MealHabitsPhase.preparing || MealHabitsPhase.checking =>
          _tr('Vérification…', 'Checking…', 'جارٍ التحقق…'),
        MealHabitsPhase.enabling => _tr('Activation en cours…', 'Enabling…', 'جارٍ التفعيل…'),
        MealHabitsPhase.unavailable => _tr('Désactivées', 'Off', 'متوقفة'),
      };
      final description = unconfirmed
          ? _tr('Habitudes masquées. La désactivation n’a pas pu être confirmée.',
              'Habits hidden. Turning off could not be confirmed.',
              'العادات مخفية. تعذّر تأكيد الإيقاف.')
          : unavailable
              ? _tr('Habitudes masquées. Activation ou vérification impossible.',
                  'Habits hidden. Activation or verification unavailable.',
                  'العادات مخفية. تعذّر التفعيل أو التحقق.')
              : stopping || checking || enabling || preparing
                  ? _tr('Habitudes masquées. Vérification en cours.',
                      'Habits hidden. Checking…', 'العادات مخفية. جارٍ التحقق.')
                  : _tr('Affiche les aliments souvent notés dans ce coffre, pour cette session. Aucun envoi.',
                      'Shows foods often logged in this vault for this session. No data sent.',
                      'عرض الأطعمة المسجّلة كثيرًا في هذه الخزنة خلال هذه الجلسة. لا تُرسل البيانات.');
      final buttonLabel = stopping
          ? status
          : unconfirmed
              ? _tr('Réessayer la désactivation', 'Retry turning off', 'إعادة محاولة الإيقاف')
              : unavailable
                  ? _tr('Réessayer la vérification', 'Retry checking', 'إعادة محاولة التحقق')
                  : on || checking || enabling
                      ? _tr('Désactiver', 'Turn off', 'إيقاف')
                      : _tr('Activer pour cette session', 'Enable for this session', 'التفعيل لهذه الجلسة');
      final VoidCallback? action = stopping || preparing
          ? null
          : on || checking || enabling || unconfirmed
              ? () => unawaited(controller.stop())
              : unavailable
                  ? () => unawaited(controller.retryPreparation())
                  : controller.canEnable
                      ? () => unawaited(controller.enable())
                      : null;
      final bodyStyle = TextStyle(
        fontSize: 12, height: 1.4, color: AminaTheme.textSecondary(context),
      );
      final titleStyle = TextStyle(
        fontSize: 13, fontWeight: FontWeight.w600,
        color: AminaTheme.textPrimary(context),
      );
      // Explicit foreground/border contrast instead of inheriting the
      // bright accent used by the compact app-wide button theme.
      final border = AminaTheme.isDark(context)
          ? AminaTheme.dark300 : AminaTheme.teal700;
      final buttonStyle = OutlinedButton.styleFrom(
        foregroundColor: AminaTheme.textPrimary(context),
        disabledForegroundColor: AminaTheme.textSecondary(context),
        side: BorderSide(color: border),
        minimumSize: const Size(48, 48),
        visualDensity: VisualDensity.standard,
        tapTargetSize: MaterialTapTargetSize.padded,
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: TextStyle(
          fontSize: 12, fontWeight: FontWeight.w600,
          fontFamily: locale.languageCode == 'ar' ? 'NotoSansArabic' : null,
          fontFamilyFallback: kOfflineFontFallbacks,
        ),
      ).copyWith(side: WidgetStateProperty.resolveWith((states) =>
        BorderSide(color: states.contains(WidgetState.disabled)
            ? AminaTheme.divider(context) : border),
      ));
      final items = controller.items.map(mealFoodById).whereType<MealFoodItem>().toList();
      return Padding(
        padding: const EdgeInsets.only(top: 8, bottom: 12),
        child: Container(
          key: const Key('meal-habits-card'),
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: AminaTheme.surface(context),
            border: Border.all(color: AminaTheme.divider(context)),
            borderRadius: BorderRadius.circular(14),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Wrap(
                alignment: WrapAlignment.spaceBetween,
                crossAxisAlignment: WrapCrossAlignment.center,
                spacing: 12, runSpacing: 4,
                children: [
                  Text(_tr('Habitudes locales', 'Local habits', 'العادات المحلية'),
                      style: titleStyle),
                  Semantics(
                    liveRegion: true,
                    child: Text(status, key: const Key('meal-habits-status'),
                        style: bodyStyle.copyWith(fontWeight: FontWeight.w600)),
                  ),
                ],
              ),
              const SizedBox(height: 7),
              Text(description, style: bodyStyle),
              const SizedBox(height: 10),
              OutlinedButton(
                key: const Key('meal-habits-action'),
                onPressed: action, style: buttonStyle,
                child: Text(buttonLabel, textAlign: TextAlign.center),
              ),
              if (on) ...[
                const SizedBox(height: 10),
                Divider(color: AminaTheme.divider(context)),
                Text(_tr('Souvent notés', 'Often logged', 'الأطعمة المتكررة'),
                    key: const Key('meal-habits-heading'), style: titleStyle),
                if (items.isEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Text(_tr('Pas encore d’habitudes disponibles.',
                        'No habits available yet.', 'لا توجد عادات متاحة بعد.'),
                        key: const Key('meal-habits-empty'), style: bodyStyle),
                  ),
                for (final item in items)
                  Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Container(
                      key: Key('meal-habitual-${item.id}'),
                      constraints: const BoxConstraints(minHeight: 64),
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                      decoration: BoxDecoration(
                        border: Border.all(color: AminaTheme.divider(context)),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Row(
                        children: [
                          Expanded(child: Text(item.labelFor(locale), style: bodyStyle)),
                          const SizedBox(width: 10),
                          Flexible(
                            child: Align(
                              alignment: AlignmentDirectional.centerEnd,
                              child: OutlinedButton(
                                key: Key('meal-habitual-add-${item.id}'),
                                style: buttonStyle,
                                onPressed: () => unawaited(controller.select(
                                  item.id, () => onSelected(item.id),
                                )),
                                child: Text(_tr('Ajouter', 'Add', 'إضافة'),
                                    textAlign: TextAlign.center),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
              ],
            ],
          ),
        ),
      );
    },
  );
}
