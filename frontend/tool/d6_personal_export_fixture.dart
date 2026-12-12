// D6-A isolated technical fixture. Never import from lib/ or a product route.
// No DB, patient identity, persistent consent, download, network, or OS share.
import 'dart:convert';
import 'dart:typed_data';
import 'package:archive/archive.dart';
import 'package:crypto/crypto.dart';
import '../lib/services/synthetic_doctor_report.dart';
import '../lib/services/synthetic_report_formatter.dart';

enum FixtureOwner { alpha, beta }
enum PersonalFormat { pdf, csv, xlsx }

final class PersonalPreview {
  PersonalPreview._(this.owner, this.fence, this.format, this.locale, this.report)
      : digest = sha256.convert(report.format(SyntheticReportFormat.json)).toString();
  final FixtureOwner owner;
  final int fence;
  final PersonalFormat format;
  final String locale;
  final SyntheticDoctorReport report;
  final String digest;
}

final class PersonalConfirmation {
  PersonalConfirmation._(this.preview, this.expiresAtUtc);
  final PersonalPreview preview;
  final DateTime expiresAtUtc;
}

/// In-memory, single-use capability. Fixture identities only. No real gate.
final class PersonalFixtureSession {
  PersonalFixtureSession(this._owner, {this.dense = false});
  final bool dense; // Test-only; retain report cap.
  static const realPatientExportEnabled = false;
  FixtureOwner _owner;
  int _fence = 0;
  bool _locked = false;
  PersonalPreview? _active;
  PersonalConfirmation? _confirmation;

  void switchOwner(FixtureOwner owner) {
    _owner = owner;
    _invalidate();
  }
  void lock() {
    _locked = true;
    _invalidate();
  }
  void unlock() {
    _locked = false;
    _invalidate();
  }
  void revoke() => _invalidate();
  void _invalidate() {
    _fence++;
    _active = null;
    _confirmation = null;
  }

  PersonalPreview preview({
    required PersonalFormat format,
    required String locale,
    required int days,
  }) {
    if (_locked || !const ['fr','ar'].contains(locale) ||
        !const [7,21,90].contains(days)) {
      throw StateError('D6 fixture preview refused');
    }
    _invalidate();
    final end = DateTime.utc(2026,11,29,12);
    final start = end.subtract(Duration(days: days));
    final values = _owner == FixtureOwner.alpha
      ? [(40,180),(10,140),(1,100)] : [(40,210),(10,170),(1,130)];
    final report = SyntheticDoctorReport(
      generatedAtUtc: end, periodStartUtc: start, periodEndUtc: end,
      observations: [
        if (dense && days == 90)
          for (final day in [90,82,74,66,58,50,42,34,26,18,10])
            SyntheticGlucoseObservation(
              recordedAtUtc: end.subtract(Duration(days:day)),
              mgDl: day == 42 ? null : 100 + day + (_owner == FixtureOwner.beta ? 30 : 0))
        else
          for (final row in values)
            if (row.$1 <= days) SyntheticGlucoseObservation(
              recordedAtUtc: end.subtract(Duration(days:row.$1)), mgDl:row.$2),
        SyntheticGlucoseObservation(
          recordedAtUtc:end.subtract(const Duration(hours:1)), mgDl:null),
      ],
    );
    return _active = PersonalPreview._(_owner,_fence,format,locale,report);
  }

  void _requireCurrent(PersonalPreview preview) {
    if (_locked || !identical(_active,preview) || preview.owner != _owner ||
        preview.fence != _fence ||
        preview.digest != sha256.convert(
          preview.report.format(SyntheticReportFormat.json)).toString()) {
      throw StateError('D6 fixture snapshot/session refused');
    }
  }

  PersonalConfirmation confirm(PersonalPreview preview, {
    required bool explicitlyConfirmed, required DateTime nowUtc,
  }) {
    _confirmation = null; // A declined/replaced confirmation cannot preserve a grant.
    _requireCurrent(preview);
    if (!explicitlyConfirmed || !nowUtc.isUtc ||
        nowUtc.isBefore(preview.report.generatedAtUtc)) {
      throw StateError('D6 fixture confirmation refused');
    }
    return _confirmation = PersonalConfirmation._(
      preview, nowUtc.add(const Duration(minutes:5)));
  }

  /// For PDF this returns UTF-8 PRINT HTML, not PDF bytes.
  /// Actual PDF conversion is a separate CI-only step with local fonts.
  Uint8List render(PersonalConfirmation confirmation, {
    required PersonalPreview preview, required DateTime nowUtc,
  }) {
    _requireCurrent(preview);
    if (!identical(_confirmation,confirmation) ||
        !identical(confirmation.preview,preview) || !nowUtc.isUtc ||
        nowUtc.isBefore(confirmation.expiresAtUtc.subtract(const Duration(minutes:5))) ||
        !nowUtc.isBefore(confirmation.expiresAtUtc)) {
      _invalidate();
      throw StateError('D6 fixture capability refused');
    }
    _invalidate(); // consume BEFORE rendering, even if formatter fails.
    return switch (preview.format) {
      PersonalFormat.csv => preview.report.format(SyntheticReportFormat.csv),
      PersonalFormat.pdf => Uint8List.fromList(utf8.encode(
        SyntheticDoctorHtml.build(report:preview.report,languageCode:preview.locale))),
      PersonalFormat.xlsx => _xlsx(preview),
    };
  }
}

String _xml(String value) => value.replaceAll('&','&amp;').replaceAll('<','&lt;')
    .replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&apos;');

/// Minimal standards-based, macro-free OOXML fixture. No external relationships,
/// formulas, embedded objects, hyperlinks or patient-supplied strings.
Uint8List _xlsx(PersonalPreview p) {
  final r=p.report;
  final ar=p.locale=='ar';
  const ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main';
  const rel='http://schemas.openxmlformats.org/package/2006/relationships';
  const docRel='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
  final rows=<List<Object?>>[
    ['SYNTHETIC ONLY - NOT A PATIENT REPORT',null,null],
    [ar?'الفترة من (UTC)':'Période du (UTC)',r.periodStartUtc.toIso8601String(),null],
    [ar?'الفترة إلى (UTC)':'Période au (UTC)',r.periodEndUtc.toIso8601String(),null],
    [ar?'تاريخ الإنشاء (UTC)':'Généré à (UTC)',r.generatedAtUtc.toIso8601String(),null],
    [ar?'التاريخ UTC':'Date UTC','mg/dL',ar?'المصدر':'Source'],
    for(final v in r.observations)
      [v.recordedAtUtc.toIso8601String(),v.mgDl,'synthetic_manual'],
  ];
  final sheet=StringBuffer('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
      '<worksheet xmlns="$ns"><sheetViews><sheetView workbookViewId="0" rightToLeft="${ar?1:0}"/></sheetViews>'
      '<cols><col min="1" max="1" width="48" customWidth="1"/>'
      '<col min="2" max="2" width="30" customWidth="1"/>'
      '<col min="3" max="3" width="24" customWidth="1"/></cols><sheetData>');
  for(var i=0;i<rows.length;i++) {
    sheet.write('<row r="${i+1}">');
    for(var j=0;j<rows[i].length;j++) {
      final v=rows[i][j];
      final address='${String.fromCharCode(65+j)}${i+1}';
      if(v==null) continue; // absent reading stays blank, not zero
      if(v is int) {
        sheet.write('<c r="$address" t="n"><v>$v</v></c>');
      } else {
        sheet.write('<c r="$address" t="inlineStr"><is><t>${_xml(v.toString())}</t></is></c>');
      }
    }
    sheet.write('</row>');
  }
  sheet.write('</sheetData></worksheet>');
  final files=<String,String>{
    '[Content_Types].xml':'<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>',
    '_rels/.rels':'<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="$rel"><Relationship Id="rId1" Type="$docRel/officeDocument" Target="xl/workbook.xml"/></Relationships>',
    'xl/workbook.xml':'<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="$ns" xmlns:r="$docRel"><sheets><sheet name="Synthetic" sheetId="1" r:id="rId1"/></sheets></workbook>',
    'xl/_rels/workbook.xml.rels':'<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="$rel"><Relationship Id="rId1" Type="$docRel/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
    'xl/worksheets/sheet1.xml':sheet.toString(),
  };
  final archive=Archive();
  for(final entry in files.entries) {
    final bytes=utf8.encode(entry.value);
    archive.addFile(ArchiveFile(entry.key,bytes.length,bytes));
  }
  return Uint8List.fromList(ZipEncoder().encode(archive));
}
