#!/usr/bin/env python3
"""Offline, read-only FDT parser: exact reserved-memory / memory layout overlap analysis."""
import struct, json, re

FDT = 'tools/tftp_root/fdt-1'
IMG = 'tools/tftp_root/kernel_raw_Image.bin'
KERN = 0x84a00000
FDT_ADDR = 0x8f800000
DRAM_BASE, DRAM_SIZE = 0x80000000, 0x20000000  # 512 MiB
UBOOT_RELOC = 0x9fd3f000


def be32(b, o):
    return struct.unpack_from('>I', b, o)[0]


def parse(b):
    magic, totalsize, off_dt_struct, off_dt_strings, off_mem_rsvmap, version = struct.unpack_from('>6I', b, 0)
    assert magic == 0xd00dfeed, hex(magic)
    # memory reservation block
    rsv = []
    o = off_mem_rsvmap
    while True:
        addr, size = struct.unpack_from('>QQ', b, o)
        o += 16
        if addr == 0 and size == 0:
            break
        rsv.append((addr, size))
    # struct block
    strings = b[off_dt_strings:off_dt_strings + 0x10000]
    nodes = []
    stack = []
    o = off_dt_struct
    while o < off_dt_struct + totalsize:
        tok = be32(b, o)
        o += 4
        if tok == 1:  # BEGIN_NODE
            e = b.index(b'\0', o)
            name = b[o:e].decode('utf-8', 'replace')
            o = e + 1
            o = (o + 3) & ~3
            stack.append(name)
            nodes.append(('/'.join(stack), {}))
        elif tok == 2:  # END_NODE
            stack.pop()
        elif tok == 3:  # PROP
            ln, nameoff = be32(b, o), be32(b, o + 4)
            o += 8
            val = b[o:o + ln]
            o = (o + ln + 3) & ~3
            e = strings.index(b'\0', nameoff)
            pname = strings[nameoff:e].decode('utf-8', 'replace')
            if stack:
                nodes[-1][1][pname] = val
        elif tok == 9:  # END
            break
        elif tok == 4:  # NOP
            pass
        else:
            raise ValueError('bad token %d at %d' % (tok, o))
    return {'totalsize': totalsize, 'rsv': rsv, 'nodes': nodes}


def reg_cells(val, addr_cells=2, size_cells=2):
    out = []
    n = 4 * (addr_cells + size_cells)
    for i in range(0, len(val) - n + 1, n):
        a = int.from_bytes(val[i:i + 4 * addr_cells], 'big')
        s = int.from_bytes(val[i + 4 * addr_cells:i + n], 'big')
        out.append((a, s))
    return out


def hx(x):
    return '0x%08x' % x


def main():
    b = open(FDT, 'rb').read()
    f = parse(b)
    img_sz = len(open(IMG, 'rb').read())
    kern_end = KERN + img_sz
    fdt_end = FDT_ADDR + f['totalsize']
    res = {
        'fdt_size': f['totalsize'], 'image_size': img_sz,
        'image_mib': round(img_sz / 1048576, 3),
        'kernel_range': [hx(KERN), hx(kern_end - 1)],
        'fdt_range': [hx(FDT_ADDR), hx(fdt_end - 1)],
        'fdt_overlaps_image_bytes': max(0, min(kern_end, fdt_end) - max(KERN, FDT_ADDR)),
        'uboot_reloc': hx(UBOOT_RELOC),
        'reserved_memory': [], 'uimage_overlaps': [], 'max_image_size_avoiding_overlap': None,
    }
    for path, props in f['nodes']:
        if path.startswith('/reserved-memory/') and 'reg' in props:
            for a, s in reg_cells(props['reg']):
                entry = {'node': path.rsplit('/', 1)[-1], 'start': hx(a), 'end': hx(a + s - 1),
                         'size_mib': round(s / 1048576, 2)}
                ov = max(0, min(kern_end, a + s) - max(KERN, a))
                entry['overlap_with_kernel_image_bytes'] = ov
                entry['overlap_mib'] = round(ov / 1048576, 3)
                res['reserved_memory'].append(entry)
                if ov:
                    res['uimage_overlaps'].append(entry['node'])
    # First reserved region at/after KERN defines max safe Image size
    starts = sorted(int(e['start'], 16) for e in res['reserved_memory'] if int(e['start'], 16) >= KERN)
    if starts:
        res['max_image_size_avoiding_overlap'] = {
            'bytes': starts[0] - KERN, 'mib': round((starts[0] - KERN) / 1048576, 3),
            'first_reserved_after_kernel_start': hx(starts[0]),
        }
    # Free contiguous window between image end and U-Boot relocation
    res['free_window_after_image'] = {'start': hx((kern_end + 4095) & ~4095),
                                      'end': hx(UBOOT_RELOC - 1),
                                      'size_mib': round((UBOOT_RELOC - kern_end) / 1048576, 2)}
    # FDT memreserve entries
    res['memreserve'] = [[hx(a), hx(a + s - 1)] for a, s in f['rsv']]
    print(json.dumps(res, ensure_ascii=False, indent=2))
    json.dump(res, open('tools/fdt_layout_1641.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
