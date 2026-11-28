"""A FIT costs a bounded amount of decoding work, not only bounded bytes (garage-054 B4, ENT-01 and D4.4).

`parse_fit` caps bytes, messages and sessions, but fitdecode decodes every field of every message, also the
`record` messages Garage discards: a file inside both caps cost about 35 s of CPU here, and some ten times that with
the production CPU, past the server's 60 s timeout. The three FIT entry points (preview, execute, resume) decode it
inside the request. The decode budget (`MAX_DECODE_UNITS`) counts, while decoding, the decoded fields of each data
message plus one unit per 8 bytes of that message, and the field definitions of each definition message; past it
the file is refused with `fit_resource_limit` and its message.

Some of fitdecode's work grows faster than a message's fields and bytes (review B4, round 1). To resolve the subfields
of a field, it scans every field definition of the message once per reference field; and each component of an array
walks the whole array. A definition may repeat a field number, so 255 copies of event.data cost about 34 ms per row,
which fields and bytes count as 287 units. Each data message therefore also counts one unit per 64 of those scans and
one per 16 of those array elements, as its definition declares them, or part of one.

Every message also costs a fixed amount, whatever its fields (review B4, round 2): about 2.9 us for a data message
and 5 us for a definition with no fields, which counted 0 units and were bounded only by `MAX_FRAMES`. A data message
therefore counts 2 units more, and a definition 3 more. And each reference field costs about 130 ns before it scans
any field definition, so it counts as 6 scans more: a flood of small event messages is bounded too.

Some values cost more than the bytes that hold them (review B4, round 3). fitdecode hands a byte field over as a tuple
of its bytes, even of a single byte, and any other field of more than one value as a tuple of them; a string is one
str. When the field is known, by the profile or as a developer field, fitdecode scales the tuple with one call per
value: arrays of a known field cost up to 3.6 us per unit, against 1.9 for the widest record. And each component of a
tuple walks it, or raises an error fitdecode skips when the tuple is too short for it, which no field counts: rows of
one-byte raw_bbi.data, whose 45 components start at bits 0, 14, 15..., cost 5.5 us per unit. A data message therefore
also counts one unit per 8 values of the tuples fitdecode scales, plus 2 values per tuple, or part of one; and each
component of a tuple counts as walking at least 2 elements.

The files are synthetic, built here with valid CRCs, never user files, and each one is built once. CPU is
`time.process_time` of this process, compared with the CPU of decoding the reference ride (9 hours at 1 Hz, 25 fields
per record, a lap every 5 minutes and 3 sessions), measured once per module: the comparison does not depend on the
machine, and other load on it does not make a test pass or fail.
"""
from functools import lru_cache
from math import ceil
import struct
import time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase
from django.test.client import BOUNDARY, encode_multipart
from django.urls import reverse
from fitdecode import profile
from fitdecode.utils import compute_crc

from .importers import fit
from .importers.fit import parse_fit
from .models import ActivitySource, ImportRun, Ride
from .services.import_history import preview_fit, start_fit_import
from .tests_fit_import import activity, container, message, session

TOO_MUCH = 'El FIT contiene demasiados datos para importarlo.'
CORRUPT = 'El FIT está corrupto o no se puede decodificar íntegramente.'
# Measured cuts against the reference: 1.45 (widest file), 1.33 (definitions only), 1.76 (arrays). Without the budget
# the widest file costs about 18 times the reference.
CPU_FACTOR = 2


def _definition(local, global_num, fields, developer=()):
    """Fields are (number, bytes, base type); developer fields are (number, bytes, developer index)."""
    header = bytes([0x40 | (0x20 if developer else 0) | local, 0, 0]) + struct.pack('<HB', global_num, len(fields))
    definition = header + b''.join(bytes(f) for f in fields)
    return definition + (bytes([len(developer)]) + b''.join(bytes(f) for f in developer) if developer else b'')


def _container(body):
    header = struct.pack('<BBHI4s', 14, 0x20, 2132, len(body), b'.FIT')
    header += struct.pack('<H', compute_crc(header))
    data = header + body
    return data + struct.pack('<H', compute_crc(data))


FILE_ID = _definition(0, 0, [(0, 1, 0x00)]) + b'\x00\x04'  # file_id.type = activity
# One cycling session (sport 2) with start, distance, timer and elapsed time: the file is importable.
SESSION_ROW = b'\x02' + struct.pack('<I', 1_100_000_000) + b'\x02' + struct.pack('<III', 4_000_000, 720_000, 730_000)
SESSION = _definition(2, 18, [(2, 4, 0x86), (5, 1, 0x00), (9, 4, 0x86), (8, 4, 0x86), (7, 4, 0x86)]) + SESSION_ROW
# A record of 25 fields (def_num, bytes, base type), as a cycling computer writes it; the 6-hour control uses the first 12.
RIDE_FIELDS = [(253, 4, 0x86), (0, 4, 0x85), (1, 4, 0x85), (2, 2, 0x84), (3, 1, 0x02), (4, 1, 0x02), (5, 4, 0x86),
               (6, 2, 0x84), (7, 2, 0x84), (13, 1, 0x01), (73, 4, 0x86), (78, 4, 0x86), (9, 2, 0x83), (29, 4, 0x86),
               (30, 1, 0x02), (31, 1, 0x02), (32, 2, 0x83), (33, 2, 0x84), (43, 1, 0x02), (44, 1, 0x02), (45, 1, 0x02),
               (46, 1, 0x02), (47, 1, 0x02), (53, 1, 0x02), (81, 1, 0x02)]
LAP_FIELDS = [(253, 4, 0x86), (2, 4, 0x86), (7, 4, 0x86), (8, 4, 0x86), (9, 4, 0x86), (0, 1, 0x00), (1, 1, 0x00),
              (13, 2, 0x84), (14, 2, 0x84), (254, 2, 0x84)]
# A record with all 255 field numbers, one byte each. fitdecode adds 6 component fields to it: 261 decoded fields
# in 256 bytes, so 261 + 256 // 8 + 2 = 295 units per row.
WIDE_DEFINITION = _definition(1, 20, [(number, 1, 0x0D) for number in range(255)])
WIDE_ROW = b'\x01' + b'\x07' * 255
WIDE_ROW_UNITS = 295
# A definition with no fields, and its data message: only the record header.
EMPTY_DEFINITION = _definition(3, 20, [])
EMPTY_ROW = b'\x03'
# Two event.data (21, 3) of 1 byte that no subfield matches: each of its 24 reference fields scans both definitions.
SMALL_EVENT_DEFINITION = _definition(3, 21, [(3, 1, 0x02)] * 2)
SMALL_EVENT_ROW = b'\x03\x07\x07'
# A record of 255 byte arrays of 255 bytes, all invalid (0xFF): fitdecode hands each one over as None.
ARRAY_DEFINITION = _definition(4, 20, [(number, 255, 0x0D) for number in range(255)])
ARRAY_ROW = b'\x04' + b'\xff' * (255 * 255)
# event.data (21, 3) has 23 subfields with 24 reference fields: 255 copies of it cost 255 x 24 x 255 scans per row.
SUBFIELD_DEFINITION = _definition(1, 21, [(3, 1, 0x02)] * 255)
SUBFIELD_ROW = b'\x01' + b'\x07' * 255
# ant_rx.mesg_data (80, 2) has 9 components: each of them walks the whole 255-byte array.
COMPONENT_ARRAY_DEFINITION = _definition(1, 80, [(2, 255, 0x0D)] * 255)
COMPONENT_ARRAY_ROW = b'\x01' + b'\x07' * (255 * 255)
# raw_bbi.data (372, 1) has 45 components at bits 0, 14, 15, 16...: as a 1-byte byte field each copy is a 1-tuple, and
# 44 of its components raise an error fitdecode skips.
ONE_BYTE_COMPONENT_DEFINITION = _definition(1, 372, [(1, 1, 0x0D)] * 255)
ONE_BYTE_COMPONENT_ROW = b'\x01' + b'\x07' * 255
# record.enhanced_altitude (20, 78; scale 5, offset 500) as 255 uint8[255]: fitdecode scales each value.
SCALED_ARRAY_DEFINITION = _definition(1, 20, [(78, 255, 0x02)] * 255)
SCALED_ARRAY_ROW = b'\x01' + b'\x07' * (255 * 255)
# A developer (index 0) whose field 9 is uint8, and a record of 255 copies of that field as uint8[255]: fitdecode passes
# each value through the developer field too.
DEVELOPER_UINT8 = (_definition(5, 207, [(3, 1, 0x02), (1, 16, 0x0D)]) + b'\x05\x00' + bytes(range(16))
                   + _definition(6, 206, [(0, 1, 0x02), (1, 1, 0x02), (2, 1, 0x02), (3, 15, 0x07)])
                   + b'\x06\x00\x09\x02' + b'total_distance\x00')
DEVELOPER_ARRAY_DEFINITION = _definition(1, 20, [], developer=[(9, 255, 0)] * 255)
DEVELOPER_ARRAY_ROW = b'\x01' + b'\x07' * (255 * 255)


@lru_cache(maxsize=None)
def ride(hours, fields=25):
    """`hours` at 1 Hz with `fields` per record, a lap of 10 fields every 300 records and 3 cycling sessions."""
    record_fields = RIDE_FIELDS[:fields]
    record = b'\x01' + b''.join(b'\x01' * size for _, size, _ in record_fields)
    lap = b'\x03' + b''.join(b'\x01' * size for _, size, _ in LAP_FIELDS)
    laps, rest = divmod(hours * 3600, 300)
    body = (FILE_ID + _definition(1, 20, record_fields) + _definition(3, 19, LAP_FIELDS)
            + (record * 300 + lap) * laps + record * rest)
    return _container(body + SESSION + SESSION_ROW * 2)


@lru_cache(maxsize=None)
def six_hour_ride():
    """The review's control: 21,600 records of 12 fields and one session (0.7 MB)."""
    record_fields = RIDE_FIELDS[:12]
    row = b'\x01' + b''.join(b'\x01' * size for _, size, _ in record_fields)
    return _container(FILE_ID + _definition(1, 20, record_fields) + row * 21_600 + SESSION)


@lru_cache(maxsize=None)
def widest_fit_within_the_cap():
    """As many 255-field records as fit under MAX_FILE_BYTES, then a valid cycling session (the review's file)."""
    fixed = 14 + len(FILE_ID) + len(WIDE_DEFINITION) + len(SESSION) + 2
    rows = (fit.MAX_FILE_BYTES - fixed) // len(WIDE_ROW)
    return _container(FILE_ID + WIDE_DEFINITION + WIDE_ROW * rows + SESSION)


@lru_cache(maxsize=None)
def definitions_only():
    """20,400 definitions of 255 fields and one session, under MAX_FILE_BYTES: no data message would count."""
    fixed = 14 + len(FILE_ID) + len(SESSION) + 2
    count = (fit.MAX_FILE_BYTES - fixed) // len(WIDE_DEFINITION)
    return _container(FILE_ID + WIDE_DEFINITION * count + SESSION)


@lru_cache(maxsize=None)
def fields_then_arrays():
    """Wide records up to 90 % of the budget, then invalid byte arrays up to MAX_FILE_BYTES, then a session.

    Counted by fields alone (or by array elements, none for an invalid array) it stays under the budget.
    """
    rows = int(0.9 * fit.MAX_DECODE_UNITS) // WIDE_ROW_UNITS
    head = FILE_ID + WIDE_DEFINITION + WIDE_ROW * rows + ARRAY_DEFINITION
    arrays = (fit.MAX_FILE_BYTES - (14 + len(head) + len(SESSION) + 2)) // len(ARRAY_ROW)
    return _container(head + ARRAY_ROW * arrays + SESSION)


@lru_cache(maxsize=None)
def repeated_subfield_fields():
    """200 rows of 255 copies of event.data: 52 KB, and 57,977 units by fields and bytes alone (3.9 % of the budget).

    The session is defined between the event definition and its rows: each row is counted by the definition of its
    own local message, not by the last definition read.
    """
    return _container(FILE_ID + SUBFIELD_DEFINITION + SESSION + SUBFIELD_ROW * 200)


@lru_cache(maxsize=None)
def component_arrays_within_the_cap():
    """As many rows of 255 ant_rx.mesg_data arrays of 255 bytes as fit under MAX_FILE_BYTES, after a valid session."""
    head = FILE_ID + COMPONENT_ARRAY_DEFINITION + SESSION
    rows = (fit.MAX_FILE_BYTES - (14 + len(head) + 2)) // len(COMPONENT_ARRAY_ROW)
    return _container(head + COMPONENT_ARRAY_ROW * rows)


@lru_cache(maxsize=None)
def widest_records_then_frames_with_no_fields(empty_definitions):
    """Widest records to 1,000 units under the budget, then frames with no fields up to MAX_FRAMES, then a session.

    The frames are empty definitions, or the data messages of one: 494,900 of them, which cost about 2.5 s or 1.5 s of
    CPU here. Each one used to count 0 units, and the file was accepted after more than twice the reference ride.
    """
    rows = (fit.MAX_DECODE_UNITS - 1_000) // WIDE_ROW_UNITS
    # The header, the CRC and the other messages fit in the 16 frames left.
    frames = fit.MAX_FRAMES - rows - 16
    empty = EMPTY_DEFINITION * frames if empty_definitions else EMPTY_DEFINITION + EMPTY_ROW * frames
    return _container(FILE_ID + WIDE_DEFINITION + WIDE_ROW * rows + empty + SESSION)


@lru_cache(maxsize=None)
def small_event_messages():
    """240,000 events of two event.data fields of 1 byte, then a session: 0.7 MB, and about 15 us of CPU per event.

    Each event counts its 2 fields, 2 units as a message and 2 x 24 x (2 + 6) = 384 reference-field scans (6 units):
    10. Counted without the 6 scans each reference field costs before scanning, they would be 6, and the 240,000 of
    them would fit in the budget after about 3.5 s of CPU here.
    """
    return _container(FILE_ID + SMALL_EVENT_DEFINITION + SMALL_EVENT_ROW * 240_000 + SESSION)


@lru_cache(maxsize=None)
def one_byte_fields_of_many_components():
    """2,756 rows of 255 one-byte raw_bbi.data, then a session: 706 KB (review B4, round 3).

    Counted by their fields, bytes and message alone, 544 units a row, they came to 1,499,546 units, just under the
    budget: the file was accepted after about 4.2 times the reference ride, and some 89 s at a tenth of a CPU.
    """
    return _container(FILE_ID + ONE_BYTE_COMPONENT_DEFINITION + ONE_BYTE_COMPONENT_ROW * 2_756 + SESSION)


@lru_cache(maxsize=None)
def arrays_of_a_scaled_profile_field():
    """178 rows of 255 enhanced_altitude uint8[255], then a session: 11.6 MB (review B4, round 3).

    Counted by their fields, bytes and message alone, 8,385 units a row, they came to 1,492,812 units, under the
    budget: the file was accepted after about 2.5 times the reference ride, and some 53 s at a tenth of a CPU.
    """
    return _container(FILE_ID + SCALED_ARRAY_DEFINITION + SCALED_ARRAY_ROW * 178 + SESSION)


@lru_cache(maxsize=None)
def arrays_of_a_developer_field():
    """178 rows of 255 uint8[255] of a developer field, then a session: 11.6 MB.

    Counted by their fields, bytes and message alone, 8,385 units a row, they came to 1,492,838 units, under the
    budget, and the file was accepted after about 2.2 times the reference ride.
    """
    return _container(FILE_ID + DEVELOPER_UINT8 + DEVELOPER_ARRAY_DEFINITION + DEVELOPER_ARRAY_ROW * 178 + SESSION)


def cpu(function, *args):
    started = time.process_time()
    try:
        outcome = function(*args)
    except ValidationError as error:
        outcome = error
    return time.process_time() - started, outcome


@lru_cache(maxsize=None)
def reference():
    """CPU and outcome of decoding the reference ride with the budget at 80 %: the margin test is this decoding."""
    parse_fit(activity())  # warm up, outside the measure
    data = ride(9)
    with patch.object(fit, 'MAX_DECODE_UNITS', int(0.8 * fit.MAX_DECODE_UNITS)):
        return cpu(parse_fit, data)


def small_budget():
    """Passed by the first message of any FIT: a file_id's definition counts 4 units, 1 field definition and 3."""
    return patch.object(fit, 'MAX_DECODE_UNITS', 1)


def boundary_fit(extra=b''):
    """A small valid FIT, with a developer field, whose decode units are counted by hand in BOUNDARY_UNITS.

    `extra` messages go after the developer field's description and before the session.
    """
    developer = message(207, [(3, 2, b'\x00'), (1, 0x0D, bytes(range(16)))])
    description = message(206, [(0, 2, b'\x00'), (1, 2, b'\x09'), (2, 2, b'\x86'), (3, 7, b'total_distance\x00')])
    return activity(session(developer=[(9, 0, struct.pack('<I', 22222))]), extra=developer + description + extra)


# Each data message counts its decoded fields plus one per 8 bytes, record header included, and 2 as a message; each
# definition its field definitions, developer ones included, and 3 as a message. A data message also counts one unit
# per 8 values of the tuples fitdecode scales, and 2 values more per tuple, or part of one: a byte field of a known
# field is such a tuple, whatever its size, and so is any other array of one (a string is not).
BOUNDARY_UNITS = (
    (1 + 3) + (1 + 2 // 8 + 2)         # file_id: definition of 1 field; data of 1 field in 2 bytes
    + (2 + 3) + (2 + 18 // 8 + 2)      # developer_data_id: definition of 2 fields; data of 2 fields in 18 bytes
    + ceil((16 + 2) / 8)               # its application_id, a byte field of 16: 3
    + (4 + 3) + (4 + 19 // 8 + 2)      # field_description: definition of 4 fields; data of 4 fields in 19 bytes
    + (5 + 1 + 3) + (6 + 22 // 8 + 2)  # session: 5 native and 1 developer definitions; data of 6 fields in 22 bytes
)  # = 7 + 14 + 15 + 19 = 55
# One message more, on top of BOUNDARY_UNITS. Its data also counts one unit per 64 reference-field scans, or part of
# one (each field with subfields, or whose component fills a field with subfields, scans the native field definitions
# once per reference field, and each reference field costs 6 scans more), and one per 16 array elements walked, or
# part of 16 (each component of a tuple walks it, or raises an error fitdecode skips, and counts at least 2 elements;
# a field counts the components of whichever of it and its subfields has the most); and the values of its tuples.
RESOLUTION_BOUNDARY_CASES = [
    ('16 event.data and a developer field',
     message(21, [(3, 0x02, b'\x07')] * 16, developer=[(9, 0, struct.pack('<I', 1))]),
     (16 + 1 + 3) + (17 + 21 // 8 + 2)  # definition of 16 native and 1 developer fields; data of 17 fields in 21 bytes
     + ceil(16 * 24 * (16 + 6) / 64)),  # 16 fields x 24 reference fields x (16 definitions + 6) = 8,448 scans: 132
    ('16 event.data16, whose component fills event.data',
     message(21, [(2, 0x84, b'\x07\x00')] * 16),
     (16 + 3) + (32 + 33 // 8 + 2)      # definition of 16 fields; data of 32 (16 and their components) in 33 bytes
     + ceil(16 * 24 * (16 + 6) / 64)),  # the same 8,448 scans, for the event.data each component fills: 132
    ('a compressed_speed_distance of 255 bytes',
     message(20, [(8, 0x0D, b'\x07' * 255)]),
     (1 + 3) + (3 + 256 // 8 + 2)       # definition of 1 field; data of 3 fields (it, speed and distance) in 256 bytes
     + ceil(2 * 255 / 16)               # 2 components x 255 elements = 510 elements walked: 32
     + ceil((255 + 2) / 8)),            # a tuple of 255 values: 33
    ('8 compressed_speed_distance of 2 bytes',
     message(20, [(8, 0x0D, b'\x07\x07')] * 8),
     (8 + 3) + (24 + 17 // 8 + 2)       # definition of 8 fields; data of 24 fields (8 and 16 components) in 17 bytes
     + ceil(8 * 2 * 2 / 16)             # 8 fields x 2 components x 2 elements = 32 elements walked: 2
     + ceil(8 * (2 + 2) / 8)),          # 8 tuples of 2 values: 4
    ('an event.data of 32 uint16',
     message(21, [(3, 0x84, b'\x07\x00' * 32)]),
     (1 + 3) + (1 + 65 // 8 + 2)        # definition of 1 field; data of 1 field in 65 bytes
     + ceil(1 * 24 * (1 + 6) / 64)      # 168 scans: 3
     + ceil(4 * 32 / 16)                # 32 elements, not 64 bytes, x the 4 components of its widest subfield: 8
     + ceil((32 + 2) / 8)),             # a tuple of 32 values: 5
    ('a raw_bbi.data of 1 byte, whose components past its 8 bits fitdecode skips',
     message(372, [(1, 0x0D, b'\x07')]),
     (1 + 3) + (2 + 2 // 8 + 2)         # definition of 1 field; data of 2 fields (it and its component at bit 0) in 2
     + ceil(45 * 2 / 16)                # bytes; 45 components x 2 elements, 1 walked and 44 skipped: 6
     + ceil((1 + 2) / 8)),              # a tuple of 1 value: 1
    ('8 enhanced_altitude of 2 uint8',
     message(20, [(78, 0x02, b'\x07\x07')] * 8),
     (8 + 3) + (8 + 17 // 8 + 2)        # definition of 8 fields; data of 8 fields in 17 bytes
     + ceil(8 * (2 + 2) / 8)),          # 8 tuples of 2 values: 4
    ('4 developer fields of 2 uint32',
     message(20, [(3, 0x02, b'\x07')], developer=[(9, 0, b'\x07' * 8)] * 4),
     (1 + 4 + 3) + (5 + 34 // 8 + 2)    # definition of 1 native and 4 developer fields; data of 5 fields in 34 bytes
     + ceil(4 * (2 + 2) / 8)),          # 4 tuples of 2 values: 2
    ('an unknown record field of 4 uint8, which fitdecode does not scale',
     message(20, [(200, 0x02, b'\x07' * 4)]),
     (1 + 3) + (1 + 5 // 8 + 2)),       # definition of 1 field; data of 1 field in 5 bytes, and no tuple to scale
]  # = 173, 189, 106, 45, 31, 15, 27, 21 and 7


def string_in_an_accumulated_record_field():
    """record.cycles (18) accumulates into total_cycles: declared as a 4-byte string, fitdecode raises TypeError."""
    return activity(extra=message(20, [(18, 0x07, b'abcd')]))


def unknown_developer_base_type():
    """A field_description whose fit_base_type_id is 3, which is no FIT base type: fitdecode raises KeyError."""
    developer = message(207, [(3, 2, b'\x00'), (1, 0x0D, bytes(range(16)))])
    description = message(206, [(0, 2, b'\x00'), (1, 2, b'\x09'), (2, 2, b'\x03'), (3, 7, b'total_distance\x00')])
    return activity(extra=developer + description)


class FitDecodeBudgetTests(SimpleTestCase):
    def assert_refused(self, outcome, code='fit_resource_limit', text=TOO_MUCH):
        self.assertIsInstance(outcome, ValidationError, f'accepted with {len(getattr(outcome, "sessions", ()))} session(s)')
        self.assertEqual((outcome.code, outcome.messages), (code, [text]))

    def assert_early(self, spent):
        limit = CPU_FACTOR * reference()[0]
        self.assertLessEqual(spent, limit, f'{spent:.2f} s of CPU; the reference ride decodes in {reference()[0]:.2f} s')

    def test_the_reference_ride_fits_with_margin(self):
        spent, outcome = reference()
        self.assertNotIsInstance(outcome, ValidationError, f'refused under 80 % of the budget: {getattr(outcome, "code", "")}')
        self.assertEqual(len(outcome.sessions), 3)
        self.assertEqual({row.sport_type for row in outcome.sessions}, {'cycling'})

    def test_a_real_six_hour_ride_still_imports_quickly(self):
        spent, outcome = cpu(parse_fit, six_hour_ride())
        self.assertNotIsInstance(outcome, ValidationError)
        self.assertEqual(len(outcome.sessions), 1)
        self.assertLessEqual(spent, reference()[0], 'a third of the reference ride costs more than all of it')

    def test_a_24_hour_ride_of_25_fields_is_refused_with_the_message(self):
        """Fixes the [052] decision D4.2 (1,500,000 units): this ride decodes 3,028,979. Changes if another is chosen."""
        _, outcome = cpu(parse_fit, ride(24))
        self.assert_refused(outcome)

    def test_a_24_hour_ride_of_12_fields_is_refused_too(self):
        """D4.2: some 23 hours of 12 fields fit, and 20.8 since review B4, round 2. This ride decodes 1,732,966 units.

        The 24-hour ride of 25 fields decodes more than 3,000,000: a budget of 3,000,000 would still refuse it.
        """
        _, outcome = cpu(parse_fit, ride(24, 12))
        self.assert_refused(outcome)

    def test_the_widest_file_under_the_cap_is_refused_early(self):
        data = widest_fit_within_the_cap()
        self.assertLessEqual(len(data), fit.MAX_FILE_BYTES)
        reference()
        spent, outcome = cpu(parse_fit, data)
        self.assert_refused(outcome)
        self.assert_early(spent)

    def test_a_file_of_definitions_only_is_refused_early(self):
        data = definitions_only()
        self.assertLessEqual(len(data), fit.MAX_FILE_BYTES)
        reference()
        spent, outcome = cpu(parse_fit, data)
        self.assert_refused(outcome)
        self.assert_early(spent)

    def test_a_mixed_file_of_fields_and_arrays_is_refused_early(self):
        data = fields_then_arrays()
        self.assertLessEqual(len(data), fit.MAX_FILE_BYTES)
        reference()
        spent, outcome = cpu(parse_fit, data)
        self.assert_refused(outcome)
        self.assert_early(spent)

    def test_the_decode_budget_boundary(self):
        data = boundary_fit()
        with patch.object(fit, 'MAX_DECODE_UNITS', BOUNDARY_UNITS):
            parsed = parse_fit(data)
        self.assertEqual(len(parsed.sessions), 1)
        with patch.object(fit, 'MAX_DECODE_UNITS', BOUNDARY_UNITS - 1):
            self.assert_refused(cpu(parse_fit, data)[1])

    def test_the_decode_budget_boundary_with_two_data_messages_of_one_definition(self):
        # A heart-rate record defined once and written twice: 1 + 3 units for the definition and 1 + 2 // 8 + 2 for
        # each data message. In every other file each definition has one data message.
        data = boundary_fit(message(20, [(3, 0x02, b'\x07')]) + b'\x00\x07')
        units = BOUNDARY_UNITS + (1 + 3) + 2 * (1 + 2 // 8 + 2)
        with patch.object(fit, 'MAX_DECODE_UNITS', units):
            self.assertEqual(len(parse_fit(data).sessions), 1)
        with patch.object(fit, 'MAX_DECODE_UNITS', units - 1):
            self.assert_refused(cpu(parse_fit, data)[1])

    def test_the_decode_budget_boundary_with_subfields_and_component_arrays(self):
        event, record = profile.MESSAGE_TYPES[21].fields, profile.MESSAGE_TYPES[20].fields
        raw_bbi_data = profile.MESSAGE_TYPES[372].fields[1]
        self.assertEqual((sum(len(subfield.ref_fields) for subfield in event[3].subfields),
                          max(len(subfield.components or ()) for subfield in event[3].subfields),
                          [component.def_num for component in event[2].components], len(record[8].components),
                          len(raw_bbi_data.components),
                          [c.bit_offset for c in raw_bbi_data.components if c.bit_offset < 8],
                          raw_bbi_data.subfields, [bool(f.components or f.subfields) for f in (record[78], record[3])],
                          200 in record),
                         (24, 4, [3], 2, 45, [0], None, [False, False], False),
                         'the FIT profile of fitdecode changed: count RESOLUTION_BOUNDARY_CASES again')
        for label, extra, units in RESOLUTION_BOUNDARY_CASES:
            with self.subTest(label):
                data = boundary_fit(extra)
                with patch.object(fit, 'MAX_DECODE_UNITS', BOUNDARY_UNITS + units):
                    self.assertEqual(len(parse_fit(data).sessions), 1)
                with patch.object(fit, 'MAX_DECODE_UNITS', BOUNDARY_UNITS + units - 1):
                    self.assert_refused(cpu(parse_fit, data)[1])

    def test_a_file_repeating_a_field_with_subfields_is_refused_early(self):
        """Review B4, round 1: accepted after about 7 s of CPU here (some 70 s with the production CPU), with 52 KB."""
        reference()
        spent, outcome = cpu(parse_fit, repeated_subfield_fields())
        self.assert_refused(outcome)
        self.assert_early(spent)

    def test_a_file_of_arrays_with_many_components_is_refused_early(self):
        data = component_arrays_within_the_cap()
        self.assertLessEqual(len(data), fit.MAX_FILE_BYTES)
        reference()
        spent, outcome = cpu(parse_fit, data)
        self.assert_refused(outcome)
        self.assert_early(spent)

    def test_one_byte_fields_of_many_components_are_refused_early(self):
        """Review B4, round 3: accepted after about 8 s of CPU here, 4.2 times the reference ride, with 706 KB."""
        self.assert_refused_early(one_byte_fields_of_many_components())

    def test_the_components_fitdecode_skips_are_counted(self):
        """Review B4, round 3: a row of 255 one-byte raw_bbi.data costs about 2.9 ms, some 1,600 units at the widest
        record's rate, but counted only its fields, bytes and message: 255 + 3 for its definition, and 510 fields (each
        one and its component at bit 0) + 256 // 8 + 2 = 544 for its data."""
        data = boundary_fit(message(372, [(1, 0x0D, b'\x07')] * 255))
        with patch.object(fit, 'MAX_DECODE_UNITS', BOUNDARY_UNITS + (255 + 3) + 544):
            self.assert_refused(cpu(parse_fit, data)[1])

    def test_arrays_of_a_scaled_profile_field_are_refused_early(self):
        """Review B4, round 3: accepted after about 5 s of CPU here, 2.5 times the reference ride, with 11.6 MB."""
        self.assert_refused_early(arrays_of_a_scaled_profile_field())

    def test_arrays_of_a_developer_field_are_refused_early(self):
        self.assert_refused_early(arrays_of_a_developer_field())

    def assert_refused_early(self, data):
        self.assertLessEqual(len(data), fit.MAX_FILE_BYTES)
        reference()
        spent, outcome = cpu(parse_fit, data)
        accepted = f'accepted after {spent:.2f} s of CPU; the reference ride decodes in {reference()[0]:.2f} s'
        self.assertIsInstance(outcome, ValidationError, accepted)
        self.assert_refused(outcome)
        self.assert_early(spent)

    def test_frames_with_no_fields_after_a_full_budget_are_refused_early(self):
        """Review B4, round 2: an empty definition, or its data message, counted 0 units, and the file was accepted."""
        reference()
        for label, empty_definitions in [('empty definitions', True), ('data messages of an empty definition', False)]:
            with self.subTest(label):
                data = widest_records_then_frames_with_no_fields(empty_definitions)
                self.assertLessEqual(len(data), fit.MAX_FILE_BYTES)
                spent, outcome = cpu(parse_fit, data)
                self.assert_refused(outcome)
                self.assert_early(spent)

    def test_a_flood_of_small_event_messages_is_refused_early(self):
        """Review B4, round 2: each event counted 3 units, and the 240,000 of them were accepted."""
        reference()
        spent, outcome = cpu(parse_fit, small_event_messages())
        self.assert_refused(outcome)
        self.assert_early(spent)

    def test_each_file_pays_its_own_budget(self):
        """parse_fit keeps no state: the same file twice, or after a refused one, pays the same."""
        data = boundary_fit()
        with patch.object(fit, 'MAX_DECODE_UNITS', BOUNDARY_UNITS):
            for _ in range(3):
                self.assertEqual(len(parse_fit(data).sessions), 1)
            # Three plain sessions: 7 units of file_id and 17 per session, 58 in all.
            three = activity(session(), session(start=1_100_010_000), session(start=1_100_020_000))
            self.assert_refused(cpu(parse_fit, three)[1])
            self.assertEqual(len(parse_fit(data).sessions), 1)

    def test_errors_found_before_decoding_do_not_change(self):
        original = activity()
        with patch.object(fit, 'MAX_DECODE_UNITS', 0):
            for data, code in [(b'', 'fit_invalid_header'), (b'not fit', 'fit_invalid_header'),
                               (original[:-1], 'fit_invalid_size'), (original + b'\x00', 'fit_invalid_size')]:
                self.assertEqual(cpu(parse_fit, data)[1].code, code)
            with patch.object(fit, 'MAX_FILE_BYTES', 10):
                self.assertEqual(cpu(parse_fit, original)[1].code, 'fit_too_large')

    def test_errors_found_at_the_end_come_only_within_the_budget(self):
        broken_crc = bytearray(activity())
        broken_crc[-1] ^= 1
        for data, code in [(container(message(0, [(0, 0, b'\x04')])), 'fit_no_sessions'),
                           (container(session()), 'fit_not_activity'),
                           (bytes(broken_crc), 'fit_decode_error')]:
            self.assertEqual(cpu(parse_fit, data)[1].code, code)
            with small_budget():
                self.assert_refused(cpu(parse_fit, data)[1])

    def test_the_first_mid_stream_limit_wins(self):
        # A truncated session after the file_id: within the budget, the decoder error; past it before, the budget.
        truncated = container(message(0, [(0, 0, b'\x04')]) + session()[:-1])
        self.assertEqual(cpu(parse_fit, truncated)[1].code, 'fit_decode_error')
        with small_budget():
            self.assert_refused(cpu(parse_fit, truncated)[1])
        # Two sessions: 7 units of file_id, then 17 per session, 8 for its definition and 9 for its data (24 after the
        # first one; the second one's definition reaches 32, and its data 41).
        two_sessions = activity(session(), session(start=1_100_010_000))
        with patch.object(fit, 'MAX_SESSIONS', 1):
            self.assert_refused(cpu(parse_fit, two_sessions)[1], text='El FIT contiene demasiadas sesiones.')
            with patch.object(fit, 'MAX_DECODE_UNITS', 32):
                self.assert_refused(cpu(parse_fit, two_sessions)[1])
        with patch.object(fit, 'MAX_FRAMES', 2), patch.object(fit, 'MAX_DECODE_UNITS', 0):
            # Frame 2 is the first definition: over the budget before the frame cap is passed.
            self.assert_refused(cpu(parse_fit, two_sessions)[1])
        with patch.object(fit, 'MAX_FRAMES', 1), patch.object(fit, 'MAX_DECODE_UNITS', 0):
            self.assert_refused(cpu(parse_fit, two_sessions)[1], text='El FIT contiene demasiados mensajes.')

    def test_a_string_in_an_accumulated_record_field_is_a_decode_error(self):
        self.assert_refused(cpu(parse_fit, string_in_an_accumulated_record_field())[1], code='fit_decode_error', text=CORRUPT)

    def test_a_type_error_of_our_own_code_is_not_swallowed(self):
        """Only the decoder's iterator is translated; a TypeError of Garage's normalization still surfaces."""
        with patch('garage.importers.fit.session_from_message', side_effect=TypeError('own normalization bug')):
            with self.assertRaisesRegex(TypeError, 'own normalization bug'):
                parse_fit(activity())

    def test_an_unknown_developer_base_type_is_a_decode_error(self):
        """Review B4, round 2: fitdecode raised KeyError, and the preview answered 500."""
        self.assert_refused(cpu(parse_fit, unknown_developer_base_type())[1], code='fit_decode_error', text=CORRUPT)

    def test_a_key_error_of_our_own_code_is_not_swallowed(self):
        with patch('garage.importers.fit.session_from_message', side_effect=KeyError('own normalization bug')):
            with self.assertRaisesRegex(KeyError, 'own normalization bug'):
                parse_fit(activity())


def fit_upload(data):
    return SimpleUploadedFile('synthetic.fit', data, content_type='application/octet-stream')


class FitDecodeBudgetViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user('fit-budget-owner')

    def setUp(self):
        self.client.force_login(self.owner)

    def counts(self):
        return {model: model.objects.count() for model in (Ride, ImportRun, ActivitySource)}

    def paused_run(self):
        raw = activity(session(), session(start=1_100_010_000))
        preview = preview_fit(self.owner, raw, session_indices=[0, 1])
        run = start_fit_import(self.owner, raw, preview.token, budget=1)
        self.assertEqual((run.state, run.cursor), ('paused', 1))
        return run, raw

    def assert_preview_refuses_early(self, data):
        # Encoded before the clock starts: the time below is what the server spends, not the test client.
        body = encode_multipart(BOUNDARY, {'file': fit_upload(data), 'time_zone': 'UTC'})
        reference()
        started = time.process_time()
        # An equal but distinct string: the client re-encodes only when given the MULTIPART_CONTENT object itself.
        response = self.client.post(reverse('garage:history-preview'), body,
                                    content_type=f'multipart/form-data; boundary={BOUNDARY}')
        spent = time.process_time() - started
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['preview'])
        self.assertContains(response, TOO_MUCH)
        limit = CPU_FACTOR * reference()[0]
        self.assertLessEqual(spent, limit, f'{spent:.2f} s of CPU in the view; the reference ride decodes in {reference()[0]:.2f} s')

    def test_a_signed_in_preview_of_the_widest_file_answers_with_the_error(self):
        self.assert_preview_refuses_early(widest_fit_within_the_cap())

    def test_a_signed_in_preview_of_repeated_subfield_fields_answers_with_the_error(self):
        self.assert_preview_refuses_early(repeated_subfield_fields())

    def test_past_the_budget_the_three_views_answer_with_the_error_and_write_nothing(self):
        token = preview_fit(self.owner, activity()).token
        run, raw = self.paused_run()
        before = self.counts()
        with small_budget():
            preview = self.client.post(reverse('garage:history-preview'), {'file': fit_upload(activity()), 'time_zone': 'UTC'})
            execute = self.client.post(reverse('garage:history-execute'), {'file': fit_upload(activity()), 'preview_token': token})
            resume = self.client.post(reverse('garage:history-run', args=[run.pk]), {'file': fit_upload(raw)})
        for response in (preview, execute, resume):
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, TOO_MUCH)
        self.assertIsNone(preview.context['preview'])
        self.assertEqual(self.counts(), before)
        run.refresh_from_db()
        self.assertEqual((run.state, run.cursor, run.processed), ('paused', 1, 1))

    def test_a_string_in_an_accumulated_record_field_is_a_decode_error_in_the_three_views(self):
        """D4.4: today a 500 in each of them."""
        self.assert_decode_error_in_the_three_views(string_in_an_accumulated_record_field())

    def test_an_unknown_developer_base_type_is_a_decode_error_in_the_three_views(self):
        """Review B4, round 2: a KeyError of fitdecode was a 500 in each of them."""
        self.assert_decode_error_in_the_three_views(unknown_developer_base_type())

    def assert_decode_error_in_the_three_views(self, corrupt):
        token = preview_fit(self.owner, activity()).token
        run, _ = self.paused_run()
        before = self.counts()
        preview = self.client.post(reverse('garage:history-preview'), {'file': fit_upload(corrupt), 'time_zone': 'UTC'})
        execute = self.client.post(reverse('garage:history-execute'), {'file': fit_upload(corrupt), 'preview_token': token})
        resume = self.client.post(reverse('garage:history-run', args=[run.pk]), {'file': fit_upload(corrupt)})
        for response in (preview, execute, resume):
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, CORRUPT)
        self.assertIsNone(preview.context['preview'])
        self.assertEqual(self.counts(), before)
        run.refresh_from_db()
        self.assertEqual((run.state, run.cursor, run.processed), ('paused', 1, 1))
