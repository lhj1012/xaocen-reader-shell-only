import 'package:flutter_test/flutter_test.dart';
import 'package:xaocen_reader/sources/comic/comic_page_order.dart';
import 'package:xaocen_reader/sources/comic/comic_parser.dart';

void main() {
  group('comic page natural order', () {
    test('numeric segments sort numerically', () {
      final names = <String>[
        'page10.jpg',
        'page2.jpg',
        'page1.jpg',
      ];
      names.sort(compareComicPaths);
      expect(names, <String>['page1.jpg', 'page2.jpg', 'page10.jpg']);
    });

    test('chapter folders sort numerically before files', () {
      final names = <String>[
        'ch10/p3.jpg',
        'ch2/p1.jpg',
        'ch1/p9.jpg',
      ];
      names.sort(compareComicPaths);
      expect(names, <String>['ch1/p9.jpg', 'ch2/p1.jpg', 'ch10/p3.jpg']);
    });

    test('mixed prefixes compare by numeric run then text', () {
      final names = <String>['a10.png', 'a.jpg', 'a2.png'];
      names.sort(compareComicPaths);
      expect(names, <String>['a.jpg', 'a2.png', 'a10.png']);
    });

    test('zero padded numbers keep ascending order', () {
      final names = <String>['010.jpg', '002.jpg', '001.jpg'];
      names.sort(compareComicPaths);
      expect(names, <String>['001.jpg', '002.jpg', '010.jpg']);
    });

    test('letter segment compares before numeric segment', () {
      final names = <String>['b1.jpg', 'a2.jpg']..sort(compareComicPaths);
      expect(names, <String>['a2.jpg', 'b1.jpg']);
    });

    test('digit prefix sorts before letter prefix', () {
      final names = <String>['page1.jpg', '001.jpg']..sort(compareComicPaths);
      expect(names, <String>['001.jpg', 'page1.jpg']);
    });

    test('huge numeric segment does not overflow', () {
      final names = <String>[
        'p99999999999999999999999999.jpg',
        'p2.jpg',
      ]..sort(compareComicPaths);
      expect(names, <String>[
        'p2.jpg',
        'p99999999999999999999999999.jpg',
      ]);
    });
  });

  group('comic parser', () {
    test('rejects a container without images', () {
      final parser = ComicParser();
      expect(
        () => parser.parseBytes(const <int>[1, 2, 3]),
        throwsA(isA<ComicParseException>()),
      );
    });

    test('rejects an invalid zip container', () {
      final parser = ComicParser();
      expect(
        () => parser.parseBytes(const <int>[0, 1, 2, 3, 4]),
        throwsA(isA<ComicParseException>()),
      );
    });
  });
}
