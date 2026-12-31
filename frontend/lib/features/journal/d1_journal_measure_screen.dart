import 'dart:async';

import 'package:flutter/material.dart';

import '../../services/d1_journal_runtime_contract.dart';
import 'd1_journal_collection_v1.dart';
import 'd1_journal_measure_read_port.dart';

/// Explicit measurement-only branch of JournalScreen. No clinical row,
/// legacy provider, write action, profile inference or navigation route.
class D1JournalMeasureScreen extends StatefulWidget {
  const D1JournalMeasureScreen({
    super.key,
    required this.readPort,
    required this.onBack,
    required this.onLock,
    required this.onFailure,
  });

  final D1JournalMeasureReadPort readPort;
  final VoidCallback onBack;
  final Future<void> Function() onLock;
  final Future<void> Function(Object) onFailure;

  @override
  State<D1JournalMeasureScreen> createState() => _D1JournalMeasureScreenState();
}

class _D1JournalMeasureScreenState extends State<D1JournalMeasureScreen> {
  D1JournalRangeV1 _range = D1JournalRangeV1.last30Days;
  List<D1JournalMeasureV1>? _rows;
  bool _loading = true;
  int _request = 0;
  StreamSubscription<void>? _retired;

  String _t(String fr, String ar, String en) =>
      switch (Localizations.localeOf(context).languageCode) {
        'ar' => ar,
        'en' => en,
        _ => fr,
      };

  @override
  void initState() {
    super.initState();
    _bind();
  }

  @override
  void didUpdateWidget(covariant D1JournalMeasureScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.readPort, widget.readPort)) {
      _bind();
    }
  }

  void _bind() {
    unawaited(_retired?.cancel());
    final port = widget.readPort;
    _retired = Stream<void>.fromFuture(port.locallyRetired).listen((_) {
      if (!mounted || !identical(widget.readPort, port)) return;
      ++_request;
      setState(() {
        _rows = null;
        _loading = false;
      });
    });
    unawaited(_load());
  }

  bool _current(D1JournalMeasureReadPort port, int request) =>
      mounted && request == _request && identical(widget.readPort, port);

  Future<void> _load() async {
    final port = widget.readPort;
    final request = ++_request;
    final range = _range;
    setState(() {
      _rows = null;
      _loading = port.isActive;
    });
    if (!port.isActive) return;
    try {
      final rows = await port.readMeasures(range: range, now: DateTime.now());
      if (!_current(port, request)) return;
      if (!port.isActive) {
        setState(() => _loading = false);
        return;
      }
      final seen = <String>{};
      if (rows.any((row) => !row.evidence.hasExplicitSourceUnit ||
          row.clientUuid.isEmpty || !seen.add(row.clientUuid))) {
        throw const FormatException('Invalid measurement presentation');
      }
      final ordered = List<D1JournalMeasureV1>.of(rows)..sort((a, b) {
        final order = b.effectiveAt.compareTo(a.effectiveAt);
        return order == 0 ? a.clientUuid.compareTo(b.clientUuid) : order;
      });
      if (!_current(port, request) || !port.isActive) return;
      setState(() {
        _rows = List<D1JournalMeasureV1>.unmodifiable(ordered);
        _loading = false;
      });
    } catch (error) {
      if (!_current(port, request)) return;
      setState(() {
        _rows = null;
        _loading = false;
      });
      await widget.onFailure(error);
    }
  }

  @override
  Widget build(BuildContext context) {
    final active = widget.readPort.isActive;
    final rows = active ? _rows : null;
    return Scaffold(
      appBar: AppBar(
        automaticallyImplyLeading: false,
        leading: IconButton(
          key: const Key('d1-measure-history-back'),
          onPressed: widget.onBack,
          icon: const Icon(Icons.arrow_back),
          tooltip: _t('Retour', 'رجوع', 'Back'),
        ),
        title: Text(_t('Journal · Mesures', 'السجل · القياسات', 'Journal · Measurements')),
      ),
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(_t('Mesures uniquement · lecture seule',
                  'القياسات فقط · للقراءة فقط', 'Measurements only · read only')),
              Text(_t('Le contexte disponible se consulte par identifiant.',
                  'يمكن الاطلاع على السياق المتاح باستخدام معرّف القياس.',
                  'Available context is retrieved by reading ID.')),
              Wrap(
                spacing: 8,
                children: D1JournalRangeV1.values.map((range) => ChoiceChip(
                  key: Key('d1-measure-range-${range.days}'),
                  label: Text(switch (range) {
                    D1JournalRangeV1.last7Days => _t('7 jours', '٧ أيام', '7 days'),
                    D1JournalRangeV1.last30Days => _t('30 jours', '٣٠ يومًا', '30 days'),
                    D1JournalRangeV1.allHistory => _t('Tout', 'الكل', 'All'),
                  }),
                  selected: range == _range,
                  onSelected: active ? (_) {
                    if (range == _range) return;
                    setState(() => _range = range);
                    unawaited(_load());
                  } : null,
                )).toList(),
              ),
              OutlinedButton(
                key: const Key('d1-measure-history-lock'),
                onPressed: widget.onLock,
                child: Text(_t('Verrouiller et se déconnecter',
                    'إغلاق وتسجيل الخروج', 'Lock and sign out')),
              ),
              const SizedBox(height: 8),
              Expanded(
                child: active && _loading
                    ? const Center(child: CircularProgressIndicator())
                    : rows == null
                    ? Center(child: Text(_t('Mesures indisponibles',
                        'القياسات غير متاحة', 'Measurements unavailable')))
                    : rows.isEmpty
                    ? Center(child: Text(_t('Aucune mesure sur cette période',
                        'لا توجد قياسات في هذه الفترة', 'No measurements in this period')))
                    : ListView.builder(
                        itemCount: rows.length,
                        itemBuilder: (context, index) {
                          final row = rows[index];
                          return ListTile(
                            key: ValueKey(row.clientUuid),
                            title: Text('${row.evidence.originalRawValue} ${row.evidence.originalUnit!.ucumCode}'),
                            subtitle: Text(row.effectiveAt.toIso8601String()),
                            trailing: row.format == D1JournalMeasureFormatV1.partialSource
                                ? Text(_t('Partielle', 'جزئية', 'Partial')) : null,
                          );
                        },
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    ++_request;
    unawaited(_retired?.cancel());
    super.dispose();
  }
}
