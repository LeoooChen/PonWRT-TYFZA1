#!/usr/bin/env python3
"""Exercise the running kernel's nft flowtable in disposable network namespaces."""
import os
from pathlib import Path
import socket
import subprocess


def ip(*args):
    subprocess.run(['ip', *args], check=True)


def isolate():
    os.unshare(os.CLONE_NEWNET)
    for scope in ('default', 'all'):
        Path(f'/proc/sys/net/ipv6/conf/{scope}/accept_dad').write_text('0\n')
    ip('link', 'set', 'lo', 'up')
    return os.open('/proc/self/ns/net', os.O_RDONLY)


def endpoint(router, port, name, subnet, ipv6):
    prefix = f'2001:db8:{subnet}::' if ipv6 else f'192.0.{subnet}.'
    mask = '/64' if ipv6 else '/24'
    flags = ['nodad'] if ipv6 else []
    ip('link', 'add', port, 'type', 'veth', 'peer', 'name', name)
    ip('link', 'set', port, 'up')
    ip('addr', 'add', prefix + '1' + mask, 'dev', port, *flags)
    namespace = isolate()
    subprocess.run(['ip', 'link', 'set', name, 'netns', str(os.getpid())],
                   preexec_fn=lambda: os.setns(router), pass_fds=(router,), check=True)
    ip('link', 'set', name, 'up')
    ip('addr', 'add', prefix + '2' + mask, 'dev', name, *flags)
    ip('-6' if ipv6 else '-4', 'route', 'add', 'default', 'via', prefix + '1')
    peer = socket.socket(socket.AF_INET6 if ipv6 else socket.AF_INET, socket.SOCK_DGRAM)
    peer.settimeout(2)
    peer.bind((prefix + '2', 18880))
    os.setns(router)
    return namespace, peer


def transfer(source, destination, sequence):
    payload = sequence.to_bytes(4, 'big')
    source.sendto(payload, destination.getsockname())
    received = destination.recv(128)
    assert received == payload, (sequence, received)


def exercise(ipv6, direct):
    router = isolate()
    forwarding = 'ipv6/conf/all/forwarding' if ipv6 else 'ipv4/ip_forward'
    Path('/proc/sys/net/' + forwarding).write_text('1\n')
    client_ns, client = endpoint(router, 'lan1', 'client', 2, ipv6)
    server_ns, server = endpoint(router, 'wan0', 'server', 3, ipv6)
    flags = 'flags offload;' if direct else ''
    subprocess.run(['nft', '-f', '-'], check=True, text=True, input=f'''
table inet test {{
    flowtable ft {{ hook ingress priority 0; devices = {{ lan1, wan0 }}; {flags} }}
    chain forward {{
        type filter hook forward priority 0; policy accept;
        meta l4proto udp flow add @ft
    }}
}}
''')
    endpoints = [(server_ns, 'server', 'wan0', client, server),
                 (client_ns, 'client', 'lan1', server, client)]
    for cycle in range(4):
        namespace, name, port, source, destination = endpoints[cycle % 2]
        for sequence in range(10):
            transfer(client, server, cycle * 100 + sequence)
            transfer(server, client, cycle * 100 + sequence)
        assert '[OFFLOAD]' in Path('/proc/net/nf_conntrack').read_text()
        address = destination.getsockname()[0]
        if direct:
            mac = f'02:11:22:33:44:{cycle:02x}'
            os.setns(namespace)
            ip('link', 'set', name, 'address', mac)
            os.setns(router)
            ip('neigh', 'replace', address, 'lladdr', mac, 'nud', 'reachable', 'dev', port)
        else:
            ip('neigh', 'del', address, 'dev', port)
        transfer(source, destination, cycle * 100 + 10)
        transfer(destination, source, cycle * 100 + 11)
    client.close()
    server.close()
    for namespace in (client_ns, server_ns, router):
        os.close(namespace)
    print('IPv6' if ipv6 else 'IPv4', 'DIRECT MAC change' if direct else 'NEIGH expiry',
          'both directions passed')


if __name__ == '__main__':
    for direct in (False, True):
        for ipv6 in (False, True):
            exercise(ipv6, direct)
