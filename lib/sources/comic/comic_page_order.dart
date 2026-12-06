/// 漫画页路径的自然序比较。
///
/// 与主流漫画阅读器一致的排序规则：
///   1. 逐段比较目录层级；
///   2. 每段按「字符游标」比较：两边同时是数字时，整段数字按数值比较
///      （chapter2 < chapter10）；数值相同但位数不同时，位数少的在前
///      （page02 < page002）；
///   3. 其它字符按小写字母序比较；
///   4. 一方先结束时，剩余长度短者在前（page < page1）。
///
/// 字母段优先于数字段：'b1.jpg' 与 'a2.jpg' 先比字母（b > a），
/// 因此 a2.jpg 在前；'001.jpg' 与 'page1.jpg' 先比首字符（'0' < 'p'），
/// 因此 001.jpg 在前。
///
/// 数字段不做 int.parse：超过 2^63 的页码会抛 FormatException，
/// 这里一律按「去前导零后的长度 + 字典序」比较，永不抛异常。
///
/// 本文件不依赖任何第三方包，便于单独验证。
library;

/// 单个路径段的自然序比较。
int compareComicSegment(String left, String right) {
  var leftIndex = 0;
  var rightIndex = 0;
  while (leftIndex < left.length && rightIndex < right.length) {
    final leftCode = left.codeUnitAt(leftIndex);
    final rightCode = right.codeUnitAt(rightIndex);
    final leftIsDigit = _isDigit(leftCode);
    final rightIsDigit = _isDigit(rightCode);
    if (leftIsDigit && rightIsDigit) {
      final leftStart = leftIndex;
      final rightStart = rightIndex;
      while (leftIndex < left.length && _isDigit(left.codeUnitAt(leftIndex))) {
        leftIndex++;
      }
      while (rightIndex < right.length && _isDigit(right.codeUnitAt(rightIndex))) {
        rightIndex++;
      }
      final result = _compareNumericRuns(
        left.substring(leftStart, leftIndex),
        right.substring(rightStart, rightIndex),
      );
      if (result != 0) return result;
      continue;
    }
    final leftLower = _lowerCode(leftCode);
    final rightLower = _lowerCode(rightCode);
    if (leftLower != rightLower) return leftLower - rightLower;
    leftIndex++;
    rightIndex++;
  }
  return (left.length - leftIndex) - (right.length - rightIndex);
}

/// 漫画页路径的自然序比较（跨目录层级）。
int compareComicPaths(String left, String right) {
  final leftSegments = splitPath(left);
  final rightSegments = splitPath(right);
  final shared = leftSegments.length < rightSegments.length
      ? leftSegments.length
      : rightSegments.length;
  for (var index = 0; index < shared; index++) {
    final result = compareComicSegment(
      leftSegments[index],
      rightSegments[index],
    );
    if (result != 0) return result;
  }
  if (leftSegments.length != rightSegments.length) {
    return leftSegments.length - rightSegments.length;
  }
  return left.compareTo(right);
}

/// 按 '/' 切分路径（不依赖 path 包）。
List<String> splitPath(String value) {
  final normalized = value.replaceAll('\\', '/');
  return normalized
      .split('/')
      .where((segment) => segment.isNotEmpty && segment != '.')
      .toList(growable: false);
}

bool _isDigit(int code) => code >= 0x30 && code <= 0x39;

int _lowerCode(int code) {
  if (code >= 0x41 && code <= 0x5A) return code + 0x20;
  return code;
}

/// 比较两段数字串：先按数值（去前导零后比长度与字典序），再按位数。
int _compareNumericRuns(String left, String right) {
  final leftNormalized = _stripLeadingZeros(left);
  final rightNormalized = _stripLeadingZeros(right);
  if (leftNormalized.length != rightNormalized.length) {
    return leftNormalized.length - rightNormalized.length;
  }
  final result = leftNormalized.compareTo(rightNormalized);
  if (result != 0) return result;
  // 数值相同但位数不同：位数少的在前（page02 < page002）。
  return left.length - right.length;
}

String _stripLeadingZeros(String value) {
  var index = 0;
  while (index < value.length - 1 && value.codeUnitAt(index) == 0x30) {
    index++;
  }
  return value.substring(index);
}
