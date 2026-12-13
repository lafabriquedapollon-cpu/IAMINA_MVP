import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';

import '../../../core/data/meal_food_catalog.dart';
import '../../../core/data/meal_food_query.dart';
import '../../../core/theme/app_theme.dart';
import '../../../data/drift/database.dart';
import '../../../data/models/ai_models.dart';
import '../../../l10n/app_localizations.dart';
import '../../../services/api_client.dart';
import '../../../services/consent_service.dart';
import '../../../services/local_meal_personalization_store.dart';
import '../../../services/meal_habits_controller.dart';
import '../../../services/patient_meal_session.dart';
import 'food_category_rail.dart';
import 'food_pictogram.dart';
import 'meal_habits_card.dart';

typedef MealPhotoRecognition = Future<MealAnalysisResult?> Function();

class MealCapturePanel extends StatefulWidget {
  final List<String> selectedIds;
  final ValueChanged<List<String>> onChanged;
  final bool canUsePhotoRecognition;
  final MealPhotoRecognition? photoRecognition;

  const MealCapturePanel({
    super.key,
    required this.selectedIds,
    required this.onChanged,
    required this.canUsePhotoRecognition,
    this.photoRecognition,
  });

  @override
  State<MealCapturePanel> createState() => _MealCapturePanelState();
}

class _MealCapturePanelState extends State<MealCapturePanel>
    with WidgetsBindingObserver {
  static const int _pageSize = 24;

  final _searchController = TextEditingController();
  PatientMealSession? _mealSession;
  LocalMealPersonalizationStore? _store;
  int _sessionRevision = 0;
  MealHabitsController? _habits;
  AppDatabase? _habitsDb;
  bool _routeCurrent = true;
  bool _appForeground = true;
  bool _favoritesReady = false;
  bool _favoriteBusy = false;
  String _query = '';
  MealFoodCategory? _category;
  bool _browseAll = false;
  int _browseLimit = _pageSize;
  bool _recognizing = false;
  int _photoRevision = 0;
  ConsentService? _photoConsent;
  int? _photoConsentRevision;
  List<MealFoodItem> _photoCandidates = const <MealFoodItem>[];
  final Set<String> _proposalSelection = <String>{};
  Set<String> _favoriteIds = <String>{};
  Future<List<LogEntryData>>? _historyFuture;

  @override
  void initState() {
    super.initState();
    final lifecycle = WidgetsBinding.instance.lifecycleState;
    _appForeground = lifecycle == null || lifecycle == AppLifecycleState.resumed;
    WidgetsBinding.instance.addObserver(this);
  }

  bool get _habitsForeground => _appForeground && _routeCurrent;

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _appForeground = state == AppLifecycleState.resumed;
    _habits?.setForeground(_habitsForeground);
  }

  void _invalidatePhoto() {
    ++_photoRevision;
    _photoCandidates = const <MealFoodItem>[];
    _proposalSelection.clear();
  }

  bool _photoIsCurrent(int revision) {
    final store = _store;
    final consent = _photoConsent;
    return mounted && revision == _photoRevision &&
        widget.canUsePhotoRecognition && consent != null &&
        consent.hasConsent && consent.consentRevision == _photoConsentRevision &&
        store != null && _isCurrent(store, _sessionRevision);
  }

  @override
  void didUpdateWidget(covariant MealCapturePanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.canUsePhotoRecognition != widget.canUsePhotoRecognition) {
      _invalidatePhoto();
    }
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _routeCurrent = ModalRoute.of(context)?.isCurrent ?? true;
    final consent = context.watch<ConsentService?>();
    final consentRevision = consent?.consentRevision;
    if (!identical(consent, _photoConsent) ||
        consentRevision != _photoConsentRevision) {
      _invalidatePhoto();
      _photoConsent = consent;
      _photoConsentRevision = consentRevision;
    }
    final session = context.watch<PatientMealSession?>();
    final store = session?.current;
    final db = store == null ? null : context.read<AppDatabase>();
    if (identical(session, _mealSession) && identical(store, _store) &&
        identical(db, _habitsDb)) {
      _habits?.setForeground(_habitsForeground);
      return;
    }
    _invalidatePhoto();
    _habits?.dispose();
    _habits = null;
    _habitsDb = db;
    _mealSession = session;
    _store = store;
    final revision = ++_sessionRevision;
    _favoriteIds = <String>{};
    _favoritesReady = false;
    _favoriteBusy = false;
    _historyFuture = null;
    if (store != null && db != null) {
      _historyFuture = db.getRecentLogs(limit: 100);
      _loadFavorites(store, revision);
      if (session != null && session.ownsScope(db.patientVaultScope)) {
        _habits = MealHabitsController(
          store: store,
          isCurrent: () => _isCurrent(store, revision) &&
              identical(_habitsDb, db) && session.ownsScope(db.patientVaultScope),
          readDeclaredMeals: () async {
            if (!_isCurrent(store, revision) || !_habitsForeground ||
                !session.ownsScope(db.patientVaultScope)) {
              throw StateError('Inactive meal history');
            }
            final logs = await db.getRecentLogs(limit: 100);
            if (!_isCurrent(store, revision) || !_habitsForeground ||
                !session.ownsScope(db.patientVaultScope)) {
              throw StateError('Retired meal history');
            }
            return logs.where((log) => log.loggedAt != null)
                .map((log) => log.mealItemsJson).toList(growable: false);
          },
          excludedIds: () => {..._favoriteIds, ...widget.selectedIds},
          foreground: _habitsForeground,
        );
      }
    }
  }

  bool _isCurrent(LocalMealPersonalizationStore store, int revision) =>
      mounted && revision == _sessionRevision &&
      identical(_store, store) && identical(_mealSession?.current, store);

  bool get _canMutateFavorites =>
      _store != null && _favoritesReady && !_favoriteBusy &&
      identical(_mealSession?.current, _store);

  @override
  void dispose() {
    ++_sessionRevision;
    WidgetsBinding.instance.removeObserver(this);
    _habits?.dispose();
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _loadFavorites(
    LocalMealPersonalizationStore store, int revision,
  ) async {
    try {
      final ids = await store.load();
      if (!_isCurrent(store, revision)) return;
      setState(() {
        _favoriteIds = ids;
        _favoritesReady = true;
      });
    } catch (_) {
      // Fail closed; manual meal capture remains available.
      if (_isCurrent(store, revision)) {
        setState(() {
          _favoriteIds = <String>{};
          _favoritesReady = false;
        });
      }
    }
  }

  Future<void> _toggleFavorite(String id) async {
    final store = _store;
    final revision = _sessionRevision;
    if (store == null || !_canMutateFavorites) return;
    final remove = _favoriteIds.contains(id);
    setState(() => _favoriteBusy = true);
    try {
      if (remove) {
        await store.removeFavorite(id);
      } else {
        await store.addFavorite(id);
      }
    } catch (_) {
      // No optimistic snapshot or rollback over another tab's mutation.
    } finally {
      if (_isCurrent(store, revision)) {
        await _loadFavorites(store, revision);
        if (_isCurrent(store, revision)) {
          setState(() => _favoriteBusy = false);
        }
      }
    }
  }

  void _toggleItem(String id) {
    final next = widget.selectedIds.toSet();
    final added = next.add(id);
    if (!added) next.remove(id);
    widget.onChanged(next.toList(growable: false));
    if (added) {
      _searchController.clear();
      setState(() {
        _query = '';
        _category = null;
        _browseAll = false;
        _browseLimit = _pageSize;
      });
    }
  }

  Future<MealAnalysisResult?> _pickAndRecognize(int revision) async {
    if (!_photoIsCurrent(revision)) return null;
    final file = await ImagePicker().pickImage(
      source: ImageSource.gallery,
      imageQuality: 85,
      maxWidth: 1600,
    );
    if (file == null || !_photoIsCurrent(revision)) return null;
    final bytes = await file.readAsBytes();
    if (!_photoIsCurrent(revision)) return null;
    final lower = file.name.toLowerCase();
    final mime = lower.endsWith('.png')
        ? 'image/png'
        : lower.endsWith('.webp')
        ? 'image/webp'
        : 'image/jpeg';
    return ApiClient().analyzeMealImage(bytes, mimeType: mime);
  }

  Future<void> _recognizePhoto(AppLocalizations l10n) async {
    if (!widget.canUsePhotoRecognition || _photoConsent?.hasConsent != true) {
      _message(l10n.journalMealPhotoConsent);
      return;
    }
    if (_recognizing || !_photoIsCurrent(_photoRevision)) return;
    setState(() {
      _invalidatePhoto();
      _recognizing = true;
    });
    final revision = _photoRevision;
    try {
      final recognize = widget.photoRecognition;
      final result = await (recognize != null
          ? recognize()
          : _pickAndRecognize(revision));
      if (!_photoIsCurrent(revision)) return;
      if (result == null || result.fallback || result.foods.isEmpty) {
        setState(() {
          _photoCandidates = const <MealFoodItem>[];
          _proposalSelection.clear();
        });
        _message(l10n.journalMealPhotoUnavailable);
        return;
      }
      final matches = matchRecognizedMealFoods(result.foods);
      setState(() {
        _photoCandidates = matches;
        _proposalSelection.clear();
      });
      if (matches.isEmpty) _message(l10n.journalMealPhotoUnavailable);
    } finally {
      if (mounted) setState(() => _recognizing = false);
    }
  }

  void _confirmProposal(int revision) {
    if (!_photoIsCurrent(revision) || _proposalSelection.isEmpty) return;
    final next = <String>{...widget.selectedIds, ..._proposalSelection};
    widget.onChanged(next.toList(growable: false));
    setState(() {
      _photoCandidates = const <MealFoodItem>[];
      _proposalSelection.clear();
    });
  }

  void _message(String text) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(text), behavior: SnackBarBehavior.floating),
    );
  }

  void _clearSearch() {
    _searchController.clear();
    setState(() {
      _query = '';
      _browseLimit = _pageSize;
    });
  }

  void _changeCategory(MealFoodCategory? value) {
    setState(() {
      _category = value;
      _browseAll = value == null;
      _browseLimit = _pageSize;
    });
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final locale = Localizations.localeOf(context);
    final photoRevision = _photoRevision;
    final largeText = MediaQuery.textScalerOf(context).scale(16) >= 24;
    // Short visible label at large scale, with the full accessible name.
    final searchLabel = largeText
        ? switch (locale.languageCode) {
            'ar' => 'بحث',
            'en' => 'Search',
            _ => 'Rechercher',
          }
        : l10n.journalMealSearch;
    final selected = widget.selectedIds
        .map(mealFoodById)
        .whereType<MealFoodItem>()
        .toList(growable: false);
    final queryReady = foldMealText(_query).length >= 2;
    final browsing = _browseAll || _category != null;
    final allBrowseResults = queryMealFoods(
      MealFoodQuery(
        text: _query,
        category: _category,
        limit: mealFoodCatalog.length,
      ),
    );
    final browseResults = allBrowseResults
        .take(_browseLimit)
        .toList(growable: false);
    final hasMore = browseResults.length < allBrowseResults.length;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Text(
          l10n.journalMealCaptureTitle,
          style: TextStyle(
            color: AminaTheme.textSecondary(context),
            fontSize: 11,
            fontWeight: FontWeight.w800,
            letterSpacing: .55,
          ),
        ),
        const SizedBox(height: 5),
        Text(
          l10n.journalMealCaptureHint,
          style: TextStyle(
            color: AminaTheme.textSecondary(context),
            fontSize: 12,
            height: 1.4,
          ),
        ),
        if (selected.isNotEmpty) ...<Widget>[
          const SizedBox(height: 12),
          _subhead(l10n.journalMealSelected),
          const SizedBox(height: 7),
          Wrap(
            spacing: 7,
            runSpacing: 7,
            children: selected
                .map(
                  (item) => InputChip(
                    key: Key('meal-selected-${item.id}'),
                    avatar: ExcludeSemantics(
                      child: Text(
                        item.visual,
                        style: const TextStyle(fontSize: 15, fontFamilyFallback: kMealVisualFontFallbacks),
                      ),
                    ),
                    label: Text(item.plainLabelFor(locale)),
                    onDeleted: () => _toggleItem(item.id),
                  ),
                )
                .toList(),
          ),
        ],
        const SizedBox(height: 14),
        if (largeText) ...<Widget>[
          Text(
            searchLabel,
            key: const Key('meal-food-search-label'),
            semanticsLabel: l10n.journalMealSearch,
            style: TextStyle(
              color: AminaTheme.textPrimary(context),
              fontSize: 12,
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 6),
        ],
        Semantics(
          label: largeText ? l10n.journalMealSearch : null,
          child: TextField(
            key: const Key('meal-food-search'),
            controller: _searchController,
            onChanged: (value) => setState(() {
              _query = value;
              _browseLimit = _pageSize;
            }),
            textInputAction: TextInputAction.search,
            decoration: InputDecoration(
              label: largeText
                  ? null
                  : Text(
                      searchLabel,
                      key: const Key('meal-food-search-label'),
                      semanticsLabel: l10n.journalMealSearch,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
              hintText: largeText ? null : l10n.journalMealSearchHint,
              prefixIcon: const Icon(Icons.search_rounded),
              suffixIcon: _query.isEmpty
                  ? null
                  : IconButton(
                      key: const Key('meal-food-search-clear'),
                      tooltip: l10n.cancel,
                      constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
                      visualDensity: VisualDensity.standard,
                      onPressed: _clearSearch,
                      icon: const Icon(Icons.close_rounded),
                    ),
              filled: true,
              fillColor: AminaTheme.subtleBg(context),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AminaTheme.radiusXL),
                borderSide: BorderSide(color: AminaTheme.divider(context)),
              ),
              enabledBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(AminaTheme.radiusXL),
                borderSide: BorderSide(color: AminaTheme.divider(context)),
              ),
            ),
          ),
        ),
        if (selected.isEmpty) ...<Widget>[
          const SizedBox(height: 10),
          FoodCategoryRail(
            selected: _category,
            allSelected: _browseAll,
            onChanged: _changeCategory,
          ),
        ],
        if (_habits != null)
          MealHabitsCard(
            controller: _habits!,
            locale: locale,
            onSelected: (id) {
              if (!widget.selectedIds.contains(id)) _toggleItem(id);
            },
          ),
        const SizedBox(height: 10),
        if (_query.isNotEmpty && !queryReady)
          Text(
            l10n.journalMealSearchEmpty,
            style: TextStyle(
              color: AminaTheme.textSecondary(context),
              fontSize: 11,
            ),
          )
        else if (queryReady || browsing)
          _searchResults(
            results: browseResults,
            locale: locale,
            l10n: l10n,
            hasMore: hasMore,
          )
        else if (selected.isEmpty && _store != null &&
            identical(_mealSession?.current, _store))
          FutureBuilder<List<LogEntryData>>(
            key: ValueKey(_sessionRevision),
            future: _historyFuture,
            builder: (context, snapshot) {
              final store = _store;
              if (store == null || !identical(_mealSession?.current, store)) {
                return const SizedBox.shrink();
              }
              final logs = snapshot.data ?? const <LogEntryData>[];
              final favorites = _favoriteItems();
              final favoriteIds = favorites.map((item) => item.id).toSet();
              final recent = _recentItems(logs)
                  .where((item) => !favoriteIds.contains(item.id))
                  .take(5)
                  .toList(growable: false);
              // Directly declared recent records and explicit favorites only.
              // Derived habits are shown solely by the guarded local card.
              if (favorites.isEmpty && recent.isEmpty) {
                return const SizedBox.shrink();
              }

              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: <Widget>[
                  if (favorites.isNotEmpty)
                    _foodListSection(
                      key: const Key('meal-favorites-section'),
                      title: _favoritesLabel(locale),
                      icon: Icons.star_rounded,
                      items: favorites,
                      locale: locale,
                      rowKeyPrefix: 'meal-favorite-row',
                    ),
                  if (favorites.isNotEmpty && recent.isNotEmpty)
                    const SizedBox(height: 14),
                  if (recent.isNotEmpty)
                    _foodListSection(
                      title: l10n.journalMealRecent,
                      icon: Icons.history_rounded,
                      items: recent,
                      locale: locale,
                      rowKeyPrefix: 'meal-history',
                    ),
                ],
              );
            },
          ),
        const SizedBox(height: 16),
        OutlinedButton.icon(
          key: const Key('meal-photo-button'),
          onPressed: _recognizing ? null : () => _recognizePhoto(l10n),
          icon: _recognizing
              ? const SizedBox.square(
                  dimension: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Icon(Icons.add_a_photo_outlined, size: 18),
          label: Text(l10n.journalMealPhoto),
          style: OutlinedButton.styleFrom(
            minimumSize: const Size.fromHeight(48),
            visualDensity: VisualDensity.standard,
            tapTargetSize: MaterialTapTargetSize.padded,
            foregroundColor: AminaTheme.isDark(context)
                ? AminaTheme.teal400 : AminaTheme.teal700,
            alignment: AlignmentDirectional.centerStart,
          ),
        ),
        const SizedBox(height: 6),
        Text(
          l10n.journalMealPhotoHint,
          style: TextStyle(
            color: AminaTheme.textSecondary(context),
            fontSize: 11,
            height: 1.35,
          ),
        ),
        if (_photoIsCurrent(photoRevision) && _photoCandidates.isNotEmpty) ...<Widget>[
          const SizedBox(height: 14),
          Container(
            key: const Key('meal-photo-proposal'),
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: AminaTheme.bg(context),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: AminaTheme.divider(context)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: <Widget>[
                _subhead(l10n.journalMealPhotoProposal),
                const SizedBox(height: 4),
                Text(
                  l10n.journalMealPhotoProposalHint,
                  style: TextStyle(
                    color: AminaTheme.textSecondary(context),
                    fontSize: 11,
                    height: 1.35,
                  ),
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 7,
                  runSpacing: 7,
                  children: _photoCandidates
                      .map(
                        (item) => FilterChip(
                          key: Key('meal-photo-candidate-${item.id}'),
                          avatar: ExcludeSemantics(
                            child: Text(item.visual),
                          ),
                          label: Text(item.plainLabelFor(locale)),
                          selected: _proposalSelection.contains(item.id),
                          onSelected: (value) {
                            if (!_photoIsCurrent(photoRevision) ||
                                !_photoCandidates.contains(item)) {
                              return;
                            }
                            setState(() {
                              if (value) {
                                _proposalSelection.add(item.id);
                              } else {
                                _proposalSelection.remove(item.id);
                              }
                            });
                          },
                        ),
                      )
                      .toList(),
                ),
                const SizedBox(height: 10),
                FilledButton(
                  key: const Key('meal-photo-confirm'),
                  onPressed: _proposalSelection.isEmpty
                      ? null
                      : () => _confirmProposal(photoRevision),
                  child: Text(l10n.journalMealPhotoConfirm),
                ),
              ],
            ),
          ),
        ],
      ],
    );
  }

  Widget _searchResults({
    required List<MealFoodItem> results,
    required Locale locale,
    required AppLocalizations l10n,
    required bool hasMore,
  }) {
    if (results.isEmpty) {
      return Container(
        key: const Key('meal-search-empty'),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 16),
        decoration: BoxDecoration(
          color: AminaTheme.subtleBg(context),
          borderRadius: BorderRadius.circular(AminaTheme.radiusXL),
        ),
        child: Text(
          l10n.noData,
          style: TextStyle(
            color: AminaTheme.textSecondary(context),
            fontSize: 12,
          ),
        ),
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        _responsiveFoodList(
          items: results,
          locale: locale,
          rowKeyPrefix: 'meal-search',
        ),
        if (hasMore) ...<Widget>[
          const SizedBox(height: 10),
          TextButton.icon(
            key: const Key('meal-results-more'),
            onPressed: () => setState(() => _browseLimit += _pageSize),
            icon: const Icon(Icons.expand_more_rounded, size: 19),
            label: Text(_moreResultsLabel(locale)),
          ),
        ],
      ],
    );
  }

  Widget _foodListSection({
    Key? key,
    required String title,
    required IconData icon,
    required List<MealFoodItem> items,
    required Locale locale,
    required String rowKeyPrefix,
  }) {
    return Column(
      key: key,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Row(
          children: <Widget>[
            Icon(icon, size: 16, color: AminaTheme.accent(context)),
            const SizedBox(width: 6),
            Expanded(child: _subhead(title)),
          ],
        ),
        const SizedBox(height: 7),
        _responsiveFoodList(
          items: items,
          locale: locale,
          rowKeyPrefix: rowKeyPrefix,
        ),
      ],
    );
  }

  Widget _responsiveFoodList({
    required List<MealFoodItem> items,
    required Locale locale,
    required String rowKeyPrefix,
  }) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final twoColumns = constraints.maxWidth >= 720 && items.length > 1;
        if (!twoColumns) {
          return Column(
            children: <Widget>[
              for (var index = 0; index < items.length; index++) ...<Widget>[
                _foodRow(
                  item: items[index],
                  locale: locale,
                  key: Key('$rowKeyPrefix-${items[index].id}'),
                ),
                if (index != items.length - 1) const SizedBox(height: 7),
              ],
            ],
          );
        }

        const gap = 8.0;
        final width = (constraints.maxWidth - gap) / 2;
        return Wrap(
          spacing: gap,
          runSpacing: gap,
          children: items
              .map(
                (item) => SizedBox(
                  width: width,
                  child: _foodRow(
                    item: item,
                    locale: locale,
                    key: Key('$rowKeyPrefix-${item.id}'),
                  ),
                ),
              )
              .toList(growable: false),
        );
      },
    );
  }

  Widget _foodRow({
    required MealFoodItem item,
    required Locale locale,
    required Key key,
  }) {
    final selected = widget.selectedIds.contains(item.id);
    final scopedRow = key is ValueKey<String> &&
        (key.value.startsWith('meal-history-') ||
         key.value.startsWith('meal-favorite-row-'));
    final boundStore = _store;
    final boundRevision = _sessionRevision;
    final favorite = _store != null &&
        identical(_mealSession?.current, _store) && _favoriteIds.contains(item.id);
    final accent = AminaTheme.accent(context);
    final dark = AminaTheme.isDark(context);
    final largeText = MediaQuery.textScalerOf(context).scale(16) >= 24;

    return Material(
      key: key,
      color: selected
          ? accent.withValues(alpha: AminaTheme.isDark(context) ? .16 : .08)
          : AminaTheme.surface(context),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(AminaTheme.radiusXL),
        side: BorderSide(
          color: selected ? accent : AminaTheme.divider(context),
        ),
      ),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: () {
          if (scopedRow && (boundStore == null ||
              !_isCurrent(boundStore, boundRevision))) {
            return;
          }
          _toggleItem(item.id);
        },
        child: ConstrainedBox(
          constraints: const BoxConstraints(minHeight: 64),
          child: Padding(
            padding: const EdgeInsetsDirectional.only(
              start: 10,
              end: 6,
              top: 7,
              bottom: 7,
            ),
            child: Row(
              children: <Widget>[
                ExcludeSemantics(
                  child: FoodPictogram(
                    item: item,
                    size: 44,
                    selected: selected,
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    mainAxisAlignment: MainAxisAlignment.center,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: <Widget>[
                      Text(
                        item.plainLabelFor(locale),
                        maxLines: largeText ? null : 2,
                        overflow: largeText ? TextOverflow.clip : TextOverflow.ellipsis,
                        style: TextStyle(
                          color: AminaTheme.textPrimary(context),
                          fontSize: 13,
                          fontWeight: selected
                              ? FontWeight.w700
                              : FontWeight.w600,
                          height: 1.25,
                        ),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        mealFoodCategoryLabel(item.category, locale),
                        maxLines: largeText ? null : 1,
                        overflow: largeText ? TextOverflow.clip : TextOverflow.ellipsis,
                        style: TextStyle(
                          color: AminaTheme.textSecondary(context),
                          fontSize: 10.5,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                    ],
                  ),
                ),
                IconButton(
                  key: Key('meal-favorite-${item.id}'),
                  tooltip: _favoriteTooltip(locale, favorite),
                  onPressed: _canMutateFavorites
                      ? () => _toggleFavorite(item.id)
                      : null,
                  constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
                  visualDensity: VisualDensity.standard,
                  style: IconButton.styleFrom(
                    minimumSize: const Size(48, 48),
                    visualDensity: VisualDensity.standard,
                    tapTargetSize: MaterialTapTargetSize.padded,
                  ),
                  icon: Icon(
                    favorite ? Icons.star_rounded : Icons.star_border_rounded,
                    color: favorite
                        ? (dark ? AminaTheme.ambre400 : AminaTheme.ambre700)
                        : AminaTheme.textSecondary(context),
                    size: 21,
                  ),
                ),
                AnimatedContainer(
                  duration: const Duration(milliseconds: 160),
                  width: 30,
                  height: 30,
                  decoration: BoxDecoration(
                    color: selected
                        ? (dark ? AminaTheme.teal400 : AminaTheme.teal700)
                        : Colors.transparent,
                    shape: BoxShape.circle,
                    border: Border.all(
                      color: selected ? accent : AminaTheme.divider(context),
                    ),
                  ),
                  alignment: Alignment.center,
                  child: Icon(
                    selected ? Icons.check_rounded : Icons.add_rounded,
                    size: 17,
                    color: selected
                        ? (dark ? AminaTheme.ink900 : Colors.white)
                        : AminaTheme.textSecondary(context),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _subhead(String text) => Text(
    text,
    style: TextStyle(
      color: AminaTheme.textPrimary(context),
      fontSize: 12,
      fontWeight: FontWeight.w700,
    ),
  );

  List<MealFoodItem> _favoriteItems() => _favoriteIds
      .map(mealFoodById)
      .whereType<MealFoodItem>()
      .toList(growable: false)
    ..sort((a, b) => a.fr.compareTo(b.fr));

  String _favoritesLabel(Locale locale) {
    return switch (locale.languageCode) {
      'ar' => 'المفضلة',
      'en' => 'Favorites',
      _ => 'Favoris',
    };
  }

  String _moreResultsLabel(Locale locale) {
    return switch (locale.languageCode) {
      'ar' => 'عرض المزيد',
      'en' => 'Show more',
      _ => 'Voir plus',
    };
  }

  String _favoriteTooltip(Locale locale, bool favorite) {
    return switch (locale.languageCode) {
      'ar' => favorite ? 'إزالة من المفضلة' : 'إضافة إلى المفضلة',
      'en' => favorite ? 'Remove from favorites' : 'Add to favorites',
      _ => favorite ? 'Retirer des favoris' : 'Ajouter aux favoris',
    };
  }

  List<MealFoodItem> _recentItems(List<LogEntryData> logs) {
    final ids = <String>[];
    for (final log in logs) {
      for (final id in decodeMealItemIds(log.mealItemsJson)) {
        if (!ids.contains(id)) ids.add(id);
        if (ids.length >= 6) break;
      }
      if (ids.length >= 6) break;
    }
    return ids.map(mealFoodById).whereType<MealFoodItem>().toList();
  }

}
