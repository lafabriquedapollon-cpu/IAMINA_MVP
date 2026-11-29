// CI-only writer: output paths and inputs are fixed synthetic fixtures.
import 'dart:io';
import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'd6_personal_export_fixture.dart';

void main(List<String> args) {
  if(args.length!=1) throw ArgumentError('Expected isolated CI output directory');
  final out=Directory(args.single)..createSync(recursive:true);
  final cases=<Map<String,Object?>>[];
  final now=DateTime.utc(2026,11,29,12,1);
  for(final owner in FixtureOwner.values) {
    for(final locale in ['fr','ar']) {
      for(final days in [7,21,90]) {
        for(final format in PersonalFormat.values) {
          final session=PersonalFixtureSession(owner);
          final p=session.preview(format:format,locale:locale,days:days);
          final grant=session.confirm(p,explicitlyConfirmed:true,nowUtc:now);
          final bytes=session.render(grant,preview:p,nowUtc:now);
          final suffix=format==PersonalFormat.pdf?'html':format.name;
          final name='${owner.name}-$locale-$days.$suffix';
          File('${out.path}/$name').writeAsBytesSync(bytes);
          cases.add({'owner':owner.name,'locale':locale,'days':days,
            'format':format.name,'file':name,'sha256':sha256.convert(bytes).toString(),
            'snapshot':p.digest,
            'start':p.report.periodStartUtc.toIso8601String(),
            'end':p.report.periodEndUtc.toIso8601String(),
            'rows':[for(final row in p.report.observations)
              [row.recordedAtUtc.toIso8601String(),row.mgDl]]});
        }
      }
    }
  }
  File('${out.path}/manifest.json').writeAsStringSync(jsonEncode(cases));
}
