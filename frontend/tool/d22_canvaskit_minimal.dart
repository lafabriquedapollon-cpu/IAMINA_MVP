// Diagnostic-only: independent of application/domain/database code.
import 'dart:js_interop';
import 'dart:ui' show ImageFilter;
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';

@JS('d22Mount')
external set _mount(JSFunction fn);
@JS('d22Ready')
external set _ready(JSFunction fn);
bool _paintReady = false;
SemanticsHandle? _semantics;

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  _ready = (() => _paintReady.toJS).toJS;
  _mount = ((JSBoolean ar, JSBoolean large, JSBoolean effects) {
    _paintReady = false;
    _semantics ??= SemanticsBinding.instance.ensureSemantics();
    runApp(_Fixture(ar.toDart, large.toDart, effects.toDart));
    WidgetsBinding.instance.addPostFrameCallback((_) => _paintReady = true);
  }).toJS;
}

class _Fixture extends StatelessWidget {
  const _Fixture(this.ar, this.large, this.effects);
  final bool ar, large, effects;
  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: ThemeData(fontFamily: ar ? 'NotoSansArabic' : 'Inter',
        fontFamilyFallback: const ['Roboto', 'NotoSansArabic', 'NotoSansSymbols', 'NotoSansSymbols2']),
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context).copyWith(
          textScaler: TextScaler.linear(large ? 2 : 1),
        ),
        child: Directionality(
          textDirection: ar ? TextDirection.rtl : TextDirection.ltr,
          child: child!,
        ),
      ),
      home: Scaffold(
        backgroundColor: const Color(0xfff0f7f5),
        body: SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const SizedBox(height: 48, child: ColoredBox(color: Color(0xff19756e))),
                const SizedBox(height: 8),
                const SizedBox(height: 48, child: ColoredBox(color: Color(0xfff0b43e))),
                const SizedBox(height: 16),
                Text(ar ? 'اختبار العرض 126' : 'Rendu synthétique 126',
                  style: const TextStyle(fontSize: 20)),
                const SizedBox(height: 16),
                const TextField(decoration: InputDecoration(border: OutlineInputBorder(), hintText: '126')),
                const SizedBox(height: 16),
                if (effects) ...[
                  Container(height: 100, decoration: BoxDecoration(
                    gradient: const LinearGradient(colors: [Color(0xff19756e), Color(0xfff0b43e)]),
                    borderRadius: BorderRadius.circular(20),
                    boxShadow: const [BoxShadow(color: Color(0x5519756e), blurRadius: 18)],
                  ), child: ClipRRect(
                    borderRadius: BorderRadius.circular(20),
                    child: BackdropFilter(filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
                      child: const ColoredBox(color: Color(0x22ffffff))),
                  )),
                ] else const SizedBox(height: 100, child: ColoredBox(color: Color(0xff19756e))),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
