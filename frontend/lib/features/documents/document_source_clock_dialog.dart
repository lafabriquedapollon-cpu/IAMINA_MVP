import 'package:amina/l10n/app_localizations.dart';
import 'package:flutter/material.dart';

import '../../core/localization/document_import_localized_copy.dart';

/// Explicit metadata supplied by the patient, never inferred from the browser.
class DocumentSourceClock {
  const DocumentSourceClock({this.timezone, this.dateOrder});

  final String? timezone;
  final String? dateOrder;
}

class DocumentSourceClockDialog extends StatefulWidget {
  const DocumentSourceClockDialog({super.key});

  @override
  State<DocumentSourceClockDialog> createState() => _DocumentSourceClockDialogState();
}

class _DocumentSourceClockDialogState extends State<DocumentSourceClockDialog> {
  String _timezone = '';
  String _dateOrder = '';

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    return AlertDialog(
      constraints: const BoxConstraints(maxWidth: 520),
      title: Text(l10n.csvClockTitle),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(l10n.csvClockBody),
            const SizedBox(height: 16),
            TextField(
              key: const ValueKey('d11-source-timezone'),
              textDirection: TextDirection.ltr,
              autocorrect: false,
              maxLength: 128,
              onChanged: (value) => _timezone = value.trim(),
              decoration: InputDecoration(
                labelText: l10n.csvTimezoneLabel,
                hintText: 'Africa/Casablanca',
              ),
            ),
            const SizedBox(height: 12),
            Text(l10n.csvDateOrderLabel),
            DropdownButton<String>(
              key: const ValueKey('d11-source-date-order'),
              isExpanded: true,
              value: _dateOrder,
              items: [
                DropdownMenuItem(value: '', child: Text(l10n.csvDateOrderUnspecified)),
                DropdownMenuItem(value: 'DMY', child: Text(l10n.csvDateOrderDmy, key: const ValueKey('d11-order-dmy'))),
                DropdownMenuItem(value: 'MDY', child: Text(l10n.csvDateOrderMdy)),
              ],
              onChanged: (value) => setState(() => _dateOrder = value ?? ''),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          key: const ValueKey('d11-clock-cancel'),
          onPressed: () => Navigator.of(context).pop(),
          child: Text(l10n.cancelImport),
        ),
        FilledButton(
          key: const ValueKey('d11-source-clock-analyze'),
          onPressed: () => Navigator.of(context).pop(DocumentSourceClock(
            timezone: _timezone.isEmpty ? null : _timezone,
            dateOrder: _dateOrder.isEmpty ? null : _dateOrder,
          )),
          child: Text(l10n.csvAnalyze),
        ),
      ],
    );
  }
}
