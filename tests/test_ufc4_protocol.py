# SPDX-License-Identifier: GPL-2.0-or-later
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import ufc4_server as profile
from blaze_tdf import (BLOB, INT, LIST, MAP, OBJID, STRING, STRUCT, TIME, UNION,
                       Struct, Union, decode_struct, encode_int, encode_struct, encode_tag)


class Writer:
    def __init__(self):
        self.frames = []

    def is_closing(self):
        return False

    def write(self, data):
        self.frames.append(data)


class Ufc4ProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        profile.configure()
        cls.games = profile.games
        cls.games.GAMES.clear()
        cls.games.SEARCHES.clear()

    @classmethod
    def tearDownClass(cls):
        cls.games.GAMES.clear()
        cls.games.SEARCHES.clear()
        profile.restore()

    def test_timevalue_matches_guest_varint_wire_type(self):
        value = 1_795_896_908_504_246
        payload = encode_struct(Struct(CTIM=(TIME, value)))
        self.assertEqual(payload, encode_tag('CTIM') + b'\x00' + encode_int(value))

    def test_preauth_and_config_match_ufc4_reflection(self):
        fields, consumed = decode_struct(profile.preauth_reply(None, '192.168.1.10'))
        self.assertEqual(consumed, len(profile.preauth_reply(None, '192.168.1.10')))
        self.assertEqual(set(fields), {'ASRC', 'CIDS', 'CLID', 'CONF', 'ESRC', 'INST',
                                       'MAID', 'MINR', 'NASP', 'PILD', 'PLAT', 'QOSS',
                                       'RSRC', 'SVER'})
        self.assertEqual(fields['CLID'], (STRING, profile.SERVER_ID))
        self.assertIn('15.1.1.9.2', fields['SVER'][1])
        self.assertEqual(fields['MINR'], (INT, 0))
        config = fields['CONF'][1]
        self.assertEqual(set(config), {'CONF', 'ECFG'})
        values = dict(config['CONF'][1][2])
        self.assertEqual(values['consoleClientId'], profile.CLIENT_ID)
        self.assertEqual(values['easo_sku'], 'UFC2021_PS4')
        self.assertEqual(values['gameface_sku'], 'UFC2021')
        self.assertEqual(values['aruba_env'], 'prod')
        qos = fields['QOSS'][1]
        self.assertEqual(set(qos), {'CQFR', 'CQRR', 'LTPS', 'QCNF', 'SQRR'})
        self.assertEqual(qos['CQFR'][0], TIME)
        self.assertEqual(qos['CQRR'][0], TIME)
        self.assertEqual(qos['SQRR'][0], TIME)
        self.assertEqual(set(qos['QCNF'][1]), {'DPSP', 'QCA', 'QCP', 'QPR'})
        self.assertEqual(qos['QCNF'][1]['QCA'], (STRING, '192.168.1.10'))

    def test_login_and_user_session_match_ufc4_reflection(self):
        store = profile.auth.IdentityStore()
        account = store.account(123, 'Host')
        code = store.issue_code(account, profile.SERVER_ID)
        actual, key, payload = store.login(Struct(AUTH=(STRING, code), EXTI=(INT, 123)))
        self.assertIs(actual, account)
        reply, consumed = decode_struct(payload)
        self.assertEqual(consumed, len(payload))
        session = reply['SESS'][1]
        self.assertEqual(set(session), {'1CON', 'AIDS', 'BUID', 'FRST', 'GEO', 'KEY',
                                        'LLOG', 'MAIL', 'PDTL', 'UID'})
        self.assertEqual(set(session['AIDS'][1]), {'EAID', 'EXID', 'PLAT'})
        self.assertEqual(set(session['PDTL'][1]), {'DSNM', 'LAST', 'PID', 'STAS', 'XREF'})
        self.assertNotIn('PLAT', session['PDTL'][1])
        notice, consumed = decode_struct(profile.user_authenticated(account, key))
        self.assertEqual(consumed, len(profile.user_authenticated(account, key)))
        self.assertEqual(set(notice), {'1CON', 'AIDS', 'ALOC', 'BUID', 'CGID', 'CNTY',
                                       'DSNM', 'FRST', 'KEY', 'LAST', 'LLOG', 'MAIL',
                                       'NASP', 'PID', 'PLAT', 'UID', 'USTP', 'XREF'})
        self.assertEqual(notice['KEY'], session['KEY'])
        self.assertEqual(notice['CGID'], (OBJID, (self.games.USER_SESSIONS, 2, account.id)))
        added, consumed = decode_struct(profile.user_added(account))
        self.assertEqual(consumed, len(profile.user_added(account)))
        self.assertEqual(set(added['USER'][1]), {'AID', 'AIDS', 'ALOC', 'CNTY', 'EXID',
                                                 'ID', 'NAME', 'NASP', 'ORIG', 'PIDI'})
        self.assertNotIn('EXBB', added['USER'][1])
        self.assertEqual(set(added['DATA'][1]['QDAT'][1]), {'BWHR', 'DBPS', 'NAHR',
                                                            'NATT', 'UBPS'})

    def test_login_accepts_zero_external_id_from_ufc4_client(self):
        store = profile.auth.IdentityStore()
        account = store.account(123, 'Host')
        code = store.issue_code(account, profile.SERVER_ID)
        actual, _, _ = store.login(Struct(AUTH=(STRING, code), EXTI=(INT, 0)))
        self.assertIs(actual, account)
        code = store.issue_code(account, profile.SERVER_ID)
        with self.assertRaises(ValueError):
            store.login(Struct(AUTH=(STRING, code), EXTI=(INT, 456)))
        self.assertIs(store.redeem_code(code, profile.SERVER_ID), account)

    @staticmethod
    def network_address(ip):
        address = Struct(IP=(INT, int.from_bytes(bytes(map(int, ip.split('.'))), 'big')),
                         MACI=(INT, 0), PORT=(INT, 3659))
        return Union(2, 'VALU', STRUCT, Struct(INIP=(STRUCT, address),
                                              EXIP=(STRUCT, address), MACI=(INT, 0)))

    def search(self, account, writer, ip):
        request = Struct(
            CMGD=(STRUCT, Struct(GVER=(STRING, '1.14'),
                                 PNET=(UNION, self.network_address(ip)))),
            SCNM=(STRING, 'ufcH2HUnranked'),
        )
        return self.games.handle(self.games.START_MATCHMAKING_SCENARIO, request,
                                 account, writer, ip, lambda *_: None)

    def test_matchmaking_roster_uses_ufc4_types_and_tags(self):
        self.games.GAMES.clear()
        self.games.SEARCHES.clear()
        store = profile.auth.IdentityStore()
        host = store.account(111, 'Host')
        guest = store.account(222, 'Guest')
        host_writer, guest_writer = Writer(), Writer()
        self.search(host, host_writer, '192.168.1.2')
        _, notes = self.search(guest, guest_writer, '192.168.1.3')
        setups = [frame for _, frame in notes
                  if frame.command == self.games.NOTIFY_GAME_SETUP]
        self.assertEqual(len(setups), 2)
        for frame in setups:
            fields, consumed = decode_struct(frame.payload)
            self.assertEqual(consumed, len(frame.payload))
            self.assertEqual(fields['TELM'][0], TIME)
            self.assertEqual(set(fields['QOSS'][1]), {'DURA', 'INTV', 'SIZE'})
            game = fields['GAME'][1]
            self.assertEqual(game['GSET'][0], INT)
            self.assertEqual(game['CTIM'][0], TIME)
            self.assertEqual(set(game['NQOS'][1]), {'BWHR', 'DBPS', 'NAHR', 'NATT', 'UBPS'})
            for player in fields['PROS'][1][1]:
                self.assertNotIn('EXBL', player)
                self.assertIn('AIDS', player)
                self.assertIn('CNTY', player)
                self.assertEqual(player['PSET'][0], INT)
                self.assertEqual(player['RCRE'][0], TIME)
                self.assertEqual(player['TIME'][0], TIME)
                self.assertEqual(player['UGID'][0], OBJID)
                self.assertEqual(player['UUID'][0], STRING)

    def test_connection_validation_has_group_and_completion_uses_timevalue(self):
        self.games.GAMES.clear()
        self.games.SEARCHES.clear()
        store = profile.auth.IdentityStore()
        host = store.account(111, 'Host')
        guest = store.account(222, 'Guest')
        host_writer, guest_writer = Writer(), Writer()
        self.search(host, host_writer, '192.168.1.2')
        self.search(guest, guest_writer, '192.168.1.3')
        game = next(iter(self.games.GAMES.values()))
        notes = []
        for account, writer, target in ((host, host_writer, guest), (guest, guest_writer, host)):
            request = Struct(GID=(INT, game.gid),
                             TCG=(OBJID, (self.games.USER_SESSIONS, 2, target.id)))
            _, out = self.games.handle(self.games.MESH_ENDPOINTS_CONNECTED, request,
                                       account, writer, '192.168.1.2', lambda *_: None)
            notes.extend(out)
        validated = [decode_struct(frame.payload)[0] for _, frame in notes
                     if frame.command == self.games.NOTIFY_MATCHMAKING_CONNECTION_VALIDATED]
        self.assertEqual(len(validated), 2)
        for fields in validated:
            self.assertEqual(fields['GRID'],
                             (OBJID, (self.games.USER_SESSIONS, 2, fields['USID'][1])))
        completed = [decode_struct(frame.payload)[0] for _, frame in notes
                     if frame.command == self.games.NOTIFY_PLAYER_JOIN_COMPLETED]
        self.assertEqual(len(completed), 2)
        self.assertTrue(all(fields['TIME'][0] == TIME for fields in completed))

    def test_player_removed_notification_includes_ufc4_required_field(self):
        self.games.GAMES.clear()
        self.games.SEARCHES.clear()
        store = profile.auth.IdentityStore()
        host = store.account(111, 'Host')
        guest = store.account(222, 'Guest')
        host_writer, guest_writer = Writer(), Writer()
        request = Struct(GMCD=(STRUCT, Struct(PMAX=(INT, 2))),
                         CMGD=(STRUCT, Struct(PNET=(UNION, self.network_address('192.168.1.2')))))
        self.games.handle(self.games.CREATE_GAME, request, host, host_writer,
                          '192.168.1.2', lambda *_: None)
        game = next(iter(self.games.GAMES.values()))
        join = Struct(GID=(INT, game.gid),
                      CMGD=(STRUCT, Struct(PNET=(UNION, self.network_address('192.168.1.3')))))
        _, notes = self.games.handle(self.games.JOIN_GAME, join, guest, guest_writer,
                                     '192.168.1.3', lambda *_: None)
        joining = [decode_struct(frame.payload)[0] for _, frame in notes
                   if frame.command == self.games.NOTIFY_PLAYER_JOINING]
        self.assertEqual(joining[0]['QOST'], (INT, 0))
        leave = Struct(GID=(INT, game.gid), PID=(INT, guest.id), REAS=(INT, 7))
        _, notes = self.games.handle(self.games.REMOVE_PLAYER, leave, host, host_writer,
                                     '192.168.1.2', lambda *_: None)
        removed = [decode_struct(frame.payload)[0] for _, frame in notes
                   if frame.command == self.games.NOTIFY_PLAYER_REMOVED]
        self.assertEqual(removed[0]['LFPJ'], (INT, 0))


if __name__ == '__main__':
    unittest.main()
