#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Private UFC4 server profile over the shared Blaze transport."""
import asyncio
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ufc3_server as base
import ufc3_auth as auth
import ufc3_games as games
from blaze_tdf import (BLOB, INT, LIST, MAP, OBJID, STRING, STRUCT, TIME, UNION,
                       Frame, Struct, Union, decode_struct, encode_struct)

CLIENT_ID = 'UFC2021_PS4_CLIENT'
SERVER_ID = 'UFC2021_PS4_SERVER'
PS4_PLATFORM = 20
QOS_PORT = 17502

UFC4_CONFIG = {
    'consoleClientId': CLIENT_ID,
    'easo_sku': 'UFC2021_PS4',
    'gameface_sku': 'UFC2021',
    'aruba_env': 'prod',
}


def fetch_config() -> Struct:
    return Struct(
        CONF=(MAP, (STRING, STRING, sorted(base.CLIENT_CONFIG.items()))),
        ECFG=(MAP, (STRING, STRING, [])),
    )


def client_config_reply(request) -> bytes:
    return encode_struct(fetch_config())


def qos_config(host_ip: str) -> Struct:
    site = Struct(PSA=(STRING, host_ip), PSP=(INT, QOS_PORT))
    coordinator = Struct(DPSP=(INT, QOS_PORT), QCA=(STRING, host_ip),
                         QCP=(INT, QOS_PORT), QPR=(STRING, 'local'))
    return Struct(
        CQFR=(TIME, 30_000_000),
        CQRR=(TIME, 15_000_000),
        LTPS=(MAP, (STRING, STRUCT, [('local', site)])),
        QCNF=(STRUCT, coordinator),
        SQRR=(TIME, 60_000_000),
    )


def preauth_reply(request, host_ip: str = '127.0.0.1') -> bytes:
    return encode_struct(Struct(
        ASRC=(STRING, '303107'),
        CIDS=(LIST, (INT, base.OFFERED)),
        CLID=(STRING, SERVER_ID),
        CONF=(STRUCT, fetch_config()),
        ESRC=(STRING, '303107'),
        INST=(STRING, 'ufc-2021-ps4'),
        MAID=(INT, 0),
        MINR=(INT, 0),
        NASP=(STRING, 'cem_ea_id'),
        PILD=(STRING, ''),
        PLAT=(STRING, 'ps4'),
        QOSS=(STRUCT, qos_config(host_ip)),
        RSRC=(STRING, '303107'),
        SVER=(STRING, 'Blaze 15.1.1.9.2 (UFC 4 native port server)'),
    ))


def platform_info(account) -> Struct:
    return Struct(
        EAID=(STRUCT, Struct(NAME=(STRING, account.name), NID=(INT, account.id),
                             PCID=(INT, account.id))),
        EXID=(STRUCT, Struct(PSID=(INT, account.psn_id), SWID=(STRING, ''),
                             XBID=(INT, 0))),
        PLAT=(INT, PS4_PLATFORM),
    )


def login(self, request):
    def field(tag, kind):
        item = request.get(tag) if request else None
        if not item or item[0] != kind:
            raise ValueError('missing login field ' + tag)
        return item[1]

    account = self.redeem_code(field('AUTH', STRING), SERVER_ID, field('EXTI', INT) or None)
    key = auth.secrets.token_hex(32)
    now = int(time.time())
    persona = Struct(DSNM=(STRING, account.name), LAST=(INT, now), PID=(INT, account.id),
                     STAS=(INT, 1), XREF=(INT, account.psn_id))
    session = Struct({
        '1CON': (INT, 0), 'AIDS': (STRUCT, platform_info(account)), 'BUID': (INT, account.id),
        'FRST': (INT, 0), 'GEO': (INT, 0), 'KEY': (STRING, key), 'LLOG': (INT, now),
        'MAIL': (STRING, ''), 'PDTL': (STRUCT, persona), 'UID': (INT, account.id),
    })
    reply = encode_struct(Struct(ANON=(INT, 0), SESS=(STRUCT, session),
                                 SPAM=(INT, 0), UNDR=(INT, 0)))
    return account, key, reply


def user_authenticated(account, key):
    now = int(time.time())
    return encode_struct(Struct({
        '1CON': (INT, 0), 'AIDS': (STRUCT, platform_info(account)), 'ALOC': (INT, 1701729619),
        'BUID': (INT, account.id), 'CGID': (OBJID, (games.USER_SESSIONS, 2, account.id)),
        'CNTY': (INT, 0), 'DSNM': (STRING, account.name), 'FRST': (INT, 0), 'KEY': (STRING, key),
        'LAST': (INT, now), 'LLOG': (INT, now), 'MAIL': (STRING, ''), 'NASP': (STRING, 'cem_ea_id'),
        'PID': (INT, account.id), 'PLAT': (INT, PS4_PLATFORM), 'UID': (INT, account.id),
        'USTP': (INT, 0), 'XREF': (INT, account.psn_id),
    }))


def telemetry_config():
    return Struct(
        ADRS=(STRING, ''), ANON=(INT, 0), BKEY=(BLOB, b''), CTRY=(INT, 0),
        DISA=(STRING, 'ALL'), EDCT=(INT, 0), FILT=(STRING, ''), LOC=(INT, 1701729619),
        MINR=(INT, 0), NOOK=(STRING, ''), PENV=(STRING, 'prod'), PORT=(INT, 0),
        PURL=(STRING, ''), SDLY=(INT, 15000), SESS=(STRING, ''), SKEY=(STRING, ''),
        SPCT=(INT, 0), STIM=(STRING, 'Default'), SVNM=(STRING, ''),
    )


def post_auth(account):
    ticker = Struct(ADRS=(STRING, ''), PORT=(INT, 0), SKEY=(STRING, ''))
    options = Struct(TMOP=(INT, 0), UID=(INT, account.id))
    return encode_struct(Struct(TELE=(STRUCT, telemetry_config()),
                                 TICK=(STRUCT, ticker), UROP=(STRUCT, options)))


def user_added(account, address=None):
    user = Struct(
        AID=(INT, account.id), AIDS=(STRUCT, platform_info(account)),
        ALOC=(INT, 1701729619), CNTY=(INT, 0), EXID=(INT, account.psn_id),
        ID=(INT, account.id), NAME=(STRING, account.name), NASP=(STRING, 'cem_ea_id'),
        ORIG=(INT, account.id), PIDI=(INT, account.id),
    )
    data = Struct(
        ADDR=(UNION, address or Union()),
        BPS=(STRING, 'local'),
        QDAT=(STRUCT, Struct(BWHR=(INT, 0), DBPS=(INT, 0), NAHR=(INT, 0),
                             NATT=(INT, 0), UBPS=(INT, 0))),
    )
    return encode_struct(Struct(DATA=(STRUCT, data), USER=(STRUCT, user)))


def replicated_player(self, game):
    account = self.account
    now = self.joined_at or int(time.time() * 1_000_000)
    return Struct(
        AIDS=(STRUCT, platform_info(account)), BLOB=(BLOB, b''), CNTY=(INT, 0),
        CONG=(INT, account.id), CSID=(INT, self.slot), DSUI=(INT, 0), ENCR=(STRING, ''),
        EXID=(INT, account.psn_id), GID=(INT, game.gid), JFPS=(INT, 1),
        JVMM=(INT, int(self.matched)), LOC=(INT, 1701729619), NAME=(STRING, account.name),
        NASP=(STRING, 'cem_ea_id'), PATT=(MAP, (STRING, STRING, [])), PID=(INT, account.id),
        PNET=(UNION, self.pnet), PSET=(INT, 0), RCRE=(TIME, now), ROLE=(STRING, ''),
        SCEN=(STRING, 'ufcH2HUnranked' if self.matched else ''), SID=(INT, self.slot),
        SLOT=(INT, 0), STAT=(INT, self.state), TIDX=(INT, 0), TIME=(TIME, self.joined_at),
        UGID=(OBJID, (games.USER_SESSIONS, 2, account.id)), UID=(INT, account.id),
        UUID=(STRING, str(uuid.uuid5(uuid.NAMESPACE_URL, f'ufc4-native:{account.id}'))),
    )


_original_game_data = games.Game.data


def game_data(self):
    data = _original_game_data(self)
    common = Struct(games.field(self.request, 'CMGD', STRUCT, Struct()))
    settings = Struct(games.field(self.request, 'GMCD', STRUCT, Struct()))
    data['GGTY'] = (INT, games.field(common, 'GGTY', INT, 0))
    data['CTIM'] = (TIME, self.host.joined_at)
    data['MNCP'] = (INT, games.field(settings, 'PMIN', INT, 1))
    data['NQOS'] = (STRUCT, Struct(BWHR=(INT, 0), DBPS=(INT, 0), NAHR=(INT, 0),
                                   NATT=(INT, 0), UBPS=(INT, 0)))
    # UFC4 reflection defines GameSettings as a primitive uint32 typedef, not a struct.
    data['GSET'] = (INT, self.gset)
    return data


def game_setup(self, player, context: int = 0, reason=None) -> bytes:
    reason = reason or Union(0, 'DLSC', STRUCT, Struct(DCTX=(INT, context)))
    return encode_struct(Struct(
        GAME=(STRUCT, self.data()),
        LFPJ=(INT, 0),
        MNAM=(STRING, 'GameMode'),
        PROS=(LIST, (STRUCT, [p.replicated(self) for p in self.players])),
        QOSS=(STRUCT, Struct(DURA=(INT, 1000), INTV=(INT, 5000), SIZE=(INT, 64))),
        QOSV=(INT, 0),
        QUEU=(LIST, (STRUCT, [])),
        REAS=(UNION, reason),
        TELM=(TIME, 30_000_000),
    ))


_original_notice = games.notice


def notice(players, command, body):
    body = Struct(body)
    if command == games.NOTIFY_PLAYER_JOINING:
        body.setdefault('QOST', (INT, 0))
    elif command == games.NOTIFY_PLAYER_REMOVED:
        body.setdefault('LFPJ', (INT, 0))
    return _original_notice(players, command, body)


_original_handle = games.handle


def handle(command, request, account, writer, peer_ip, log):
    result = _original_handle(command, request, account, writer, peer_ip, log)
    if result is None:
        return None
    payload, notes = result
    fixed = []
    for target, frame in notes:
        if frame.component == games.GAME_MANAGER and frame.command in (
                games.NOTIFY_MATCHMAKING_CONNECTION_VALIDATED,
                games.NOTIFY_PLAYER_JOIN_COMPLETED,
                games.NOTIFY_PLAYER_JOINING,
                games.NOTIFY_PLAYER_REMOVED):
            fields, _ = decode_struct(frame.payload)
            if frame.command == games.NOTIFY_MATCHMAKING_CONNECTION_VALIDATED:
                fields.setdefault('GRID', (OBJID, (games.USER_SESSIONS, 2, fields['USID'][1])))
            elif frame.command == games.NOTIFY_PLAYER_JOIN_COMPLETED:
                fields['TIME'] = (TIME, fields['TIME'][1])
            elif frame.command == games.NOTIFY_PLAYER_JOINING:
                fields.setdefault('QOST', (INT, 0))
            else:
                fields.setdefault('LFPJ', (INT, 0))
            frame = Frame(frame.component, frame.command, frame.msg_num, frame.msg_type,
                          encode_struct(fields), frame.options, frame.metadata)
        fixed.append((target, frame))
    return payload, fixed


_ORIGINAL = {
    'client_id': (base.CLIENT_ID, auth.CLIENT_ID),
    'server_id': (base.SERVER_ID, auth.SERVER_ID),
    'client_config': base.CLIENT_CONFIG.copy(),
    'handlers': base.HANDLERS.copy(),
    'login': auth.IdentityStore.login,
    'user_authenticated': (auth.user_authenticated, base.user_authenticated),
    'post_auth': (auth.post_auth, base.post_auth),
    'user_added': auth.user_added,
    'replicated': games.Player.replicated,
    'game_data': games.Game.data,
    'game_setup': games.Game.setup,
    'notice': games.notice,
    'handle': games.handle,
    'client_config_reply': base.client_config_reply,
    'preauth_reply': base.preauth_reply,
}


def configure():
    base.CLIENT_ID = auth.CLIENT_ID = CLIENT_ID
    base.SERVER_ID = auth.SERVER_ID = SERVER_ID
    base.CLIENT_CONFIG.update(UFC4_CONFIG)
    auth.IdentityStore.login = login
    auth.user_authenticated = base.user_authenticated = user_authenticated
    auth.post_auth = base.post_auth = post_auth
    auth.user_added = user_added
    games.Player.replicated = replicated_player
    games.Game.data = game_data
    games.Game.setup = game_setup
    games.notice = notice
    games.handle = handle
    base.client_config_reply = client_config_reply
    base.preauth_reply = preauth_reply
    base.HANDLERS[base.UTIL, 0x1] = client_config_reply
    base.HANDLERS.pop((base.UTIL, 0x2), None)


def restore():
    base.CLIENT_ID, auth.CLIENT_ID = _ORIGINAL['client_id']
    base.SERVER_ID, auth.SERVER_ID = _ORIGINAL['server_id']
    base.CLIENT_CONFIG.clear()
    base.CLIENT_CONFIG.update(_ORIGINAL['client_config'])
    base.HANDLERS.clear()
    base.HANDLERS.update(_ORIGINAL['handlers'])
    auth.IdentityStore.login = _ORIGINAL['login']
    auth.user_authenticated, base.user_authenticated = _ORIGINAL['user_authenticated']
    auth.post_auth, base.post_auth = _ORIGINAL['post_auth']
    auth.user_added = _ORIGINAL['user_added']
    games.Player.replicated = _ORIGINAL['replicated']
    games.Game.data = _ORIGINAL['game_data']
    games.Game.setup = _ORIGINAL['game_setup']
    games.notice = _ORIGINAL['notice']
    games.handle = _ORIGINAL['handle']
    base.client_config_reply = _ORIGINAL['client_config_reply']
    base.preauth_reply = _ORIGINAL['preauth_reply']


if __name__ == '__main__':
    configure()
    try:
        asyncio.run(base.main())
    except KeyboardInterrupt:
        pass
