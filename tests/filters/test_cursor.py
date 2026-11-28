from unittest import TestCase

from parameterized import parameterized

from ddsqlmodel.filters.cursor import decode_cursor, encode_cursor


class TestCursor(TestCase):
    def test_cursor_is_direction_fingerprint_and_tokens(self):
        # Act & Assert
        self.assertEqual(encode_cursor('f6', ['1767225600000000', 'ab12'], 'next'), 'n.f6.1767225600000000.ab12')
        self.assertEqual(encode_cursor('f6', ['7'], 'prev'), 'p.f6.7')

    @parameterized.expand([('next',), ('prev',)])
    def test_decode_is_the_inverse_of_encode(self, direction):
        # Arrange
        cursor = encode_cursor('f6', ['1767225600000000', 'ab12'], direction)

        # Act
        tokens, decoded_direction = decode_cursor(cursor, 'f6', 2)

        # Assert
        self.assertEqual((tokens, decoded_direction), (['1767225600000000', 'ab12'], direction))

    @parameterized.expand(
        [
            ('empty', ''),
            ('not_a_cursor', 'garbage'),
            ('unknown_direction', 'x.f6.1.2'),
            ('other_key', 'n.aa.1.2'),
            ('fewer_tokens', 'n.f6.1'),
            ('more_tokens', 'n.f6.1.2.3'),
            ('no_tokens', 'n.f6'),
        ]
    )
    def test_decode_refuses(self, _name, cursor):
        # Act & Assert
        with self.assertRaisesRegex(ValueError, 'Cannot decode cursor'):
            decode_cursor(cursor, 'f6', 2)
