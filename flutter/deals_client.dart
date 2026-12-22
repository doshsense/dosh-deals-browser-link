// DoshSense deals client. Needs the `http` package.
// Point baseUrl at the Render address, e.g. https://doshsense-deals-api.onrender.com
// userToken returns the signed-in user's DoshSense token, which the API checks.
// Never put DOSH_API_KEY in the app.
import 'dart:convert';

import 'package:http/http.dart' as http;

class DealOption {
  DealOption.fromJson(Map<String, dynamic> j)
      : type = j['type'] as String,
        headline = j['headline'] as String,
        steps = (j['steps'] as List<dynamic>).cast<String>(),
        estimatedSavings = (j['estimated_savings'] as num?)?.toDouble(),
        checkFirst = j['certainty'] == 'check_first',
        url = Uri.parse(j['url'] as String),
        urlLabel = j['url_label'] as String;

  final String type;
  final String headline;
  final List<String> steps;
  final double? estimatedSavings;
  final bool checkFirst;
  final Uri url; // Always set
  final String urlLabel; // Suggested button text
}

class DealResult {
  DealResult.fromJson(Map<String, dynamic> j)
      : hasDeal = j['has_deal'] as bool,
        best = j['recommendation'] == null
            ? null
            : DealOption.fromJson(j['recommendation'] as Map<String, dynamic>),
        alternatives = (j['alternatives'] as List<dynamic>)
            .map((o) => DealOption.fromJson(o as Map<String, dynamic>))
            .toList(),
        cardBenefits = (j['card_benefits'] as List<dynamic>)
            .map((o) => DealOption.fromJson(o as Map<String, dynamic>))
            .toList(),
        attribution = j['attribution'] as String?;

  final bool hasDeal; // Store deals only
  final DealOption? best;
  final List<DealOption> alternatives;
  final List<DealOption> cardBenefits; // Empty unless includeCardBenefits is true
  final String? attribution; // Show this next to store deals
}

class DealsClient {
  DealsClient({required this.baseUrl, required this.userToken, http.Client? client})
      : _http = client ?? http.Client();

  final Uri baseUrl;
  final Future<String> Function() userToken;
  final http.Client _http;

  /// Returns null on any failure, so a slow or broken lookup never blocks spending.
  Future<DealResult?> bestDeal({
    String? merchant,
    String? category,
    double? amount,
    bool online = false,
    List<String> cards = const [], // e.g. 'American Express Gold Card'
    List<String> memberships = const [],
    bool includeCardBenefits = false,
  }) async {
    if ((merchant ?? '').trim().isEmpty && (category ?? '').trim().isEmpty) return null;
    try {
      final token = await userToken();
      final response = await _http
          .post(
            baseUrl.resolve('/v1/best-deal'),
            headers: {
              'Content-Type': 'application/json',
              'Authorization': 'Bearer $token',
            },
            body: jsonEncode({
              if (merchant != null) 'merchant': merchant,
              if (category != null) 'category': category,
              if (amount != null) 'amount': amount,
              'channel': online ? 'online' : 'in_store',
              'cards': cards,
              'memberships': memberships,
              'include_card_benefits': includeCardBenefits,
              'local_date': DateTime.now().toIso8601String().substring(0, 10),
            }),
          )
          .timeout(const Duration(seconds: 4));
      if (response.statusCode != 200) return null;
      return DealResult.fromJson(
          jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>);
    } catch (_) {
      return null;
    }
  }

  void close() => _http.close();
}

// Example, inside your "tap to spend" handler:
//
//   final deal = await deals.bestDeal(
//     merchant: place.name,        // or leave out and send only the category
//     category: place.primaryType, // Google Places type
//     amount: amount,
//     cards: [for (final c in plaidCards) '${c.institutionName} ${c.name}'],
//   );
//   if (deal != null && deal.hasDeal) showDealCard(deal);
