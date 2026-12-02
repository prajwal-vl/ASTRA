"""CAD files are measured correctly, units are never guessed, and bad files are refused."""
import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
pytest.importorskip("cascadio")

from simulation import cad  # noqa: E402

SIZE, MASS = np.array([2.0, 1.5, 1.0]), 300.0
INERTIA = MASS / 12 * np.array([SIZE[1] ** 2 + SIZE[2] ** 2, SIZE[0] ** 2 + SIZE[2] ** 2, SIZE[0] ** 2 + SIZE[1] ** 2])


def box(scale=1.0, kind="stl"):
    return trimesh.creation.box(SIZE * scale).export(file_type=kind)


def as_bytes(x):
    return x.encode() if isinstance(x, str) else x


def step_box(dx, dy, dz, unit="MILLI"):
    """A box written as a real STEP (AP214) solid, with its own length unit."""
    out, n = [], 0

    def add(text):
        nonlocal n
        n += 1
        out.append(f"#{n}={text};")
        return f"#{n}"

    def pt(p):
        return add("CARTESIAN_POINT('',(%s))" % ",".join(f"{float(v):.6f}" for v in p))

    def direction(d):
        return add("DIRECTION('',(%s))" % ",".join(f"{float(v):.6f}" for v in d))
    ctx = add("APPLICATION_CONTEXT('automotive design')")
    add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{ctx})")
    pc = add(f"PRODUCT_CONTEXT('',{ctx},'mechanical')")
    prod = add(f"PRODUCT('box','box','',({pc}))")
    form = add(f"PRODUCT_DEFINITION_FORMATION('','',{prod})")
    pdc = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{ctx},'design')")
    pd = add(f"PRODUCT_DEFINITION('design','',{form},{pdc})")
    pds = add(f"PRODUCT_DEFINITION_SHAPE('','',{pd})")
    lu = add(f"(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT({'.' + unit + '.' if unit else '$'},.METRE.))")
    au = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    su = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    unc = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-06),{lu},'distance_accuracy_value','')")
    gctx = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({unc}))"
               f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({lu},{au},{su}))REPRESENTATION_CONTEXT('',''))")
    c = np.array([[x, y, z] for x in (0, dx) for y in (0, dy) for z in (0, dz)], float)
    vert = [add(f"VERTEX_POINT('',{pt(p)})") for p in c]
    edges = {}

    def edge(i, j):
        a, b = min(i, j), max(i, j)
        if (a, b) not in edges:
            d = c[b] - c[a]
            length = np.linalg.norm(d)
            line = add(f"LINE('',{pt(c[a])},{add(f'VECTOR({chr(39)}{chr(39)},{direction(d / length)},{length:.6f})')})")
            edges[(a, b)] = add(f"EDGE_CURVE('',{vert[a]},{vert[b]},{line},.T.)")
        return add(f"ORIENTED_EDGE('',*,*,{edges[(a, b)]},{'.T.' if i == a else '.F.'})")
    faces = []
    # corner numbers: 4x + 2y + z, listed anticlockwise when seen from outside
    for loop in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
        e1, e2 = c[loop[1]] - c[loop[0]], c[loop[2]] - c[loop[1]]
        normal = np.cross(e1, e2)
        es = [edge(loop[k], loop[(k + 1) % 4]) for k in range(4)]
        bound = add(f"FACE_OUTER_BOUND('',{add(f'EDGE_LOOP({chr(39)}{chr(39)},({chr(44).join(es)}))')},.T.)")
        axis = add(f"AXIS2_PLACEMENT_3D('',{pt(c[loop[0]])},{direction(normal / np.linalg.norm(normal))},"
                   f"{direction(e1 / np.linalg.norm(e1))})")
        faces.append(add(f"ADVANCED_FACE('',({bound}),{add(f'PLANE({chr(39)}{chr(39)},{axis})')},.T.)"))
    shell = add(f"CLOSED_SHELL('',({','.join(faces)}))")
    brep = add(f"MANIFOLD_SOLID_BREP('',{shell})")
    origin = add(f"AXIS2_PLACEMENT_3D('',{pt((0, 0, 0))},{direction((0, 0, 1))},{direction((1, 0, 0))})")
    shape = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({origin},{brep}),{gctx})")
    add(f"SHAPE_DEFINITION_REPRESENTATION({pds},{shape})")
    head = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION((''),'2;1');\nFILE_NAME('box','',(''),(''),'','','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")
    return (head + "\n".join(out) + "\nENDSEC;\nEND-ISO-10303-21;\n").encode()


def check_box(r):
    assert np.allclose(r["size_m"], SIZE, rtol=1e-3)
    assert r["solid"] and r["volume_m3"] == pytest.approx(3.0, rel=1e-3)
    assert r["leg_height_m"] == pytest.approx(0.5, rel=1e-3)
    assert r["footprint_radius_m"] == pytest.approx(1.25, rel=1e-3)
    assert r["ref_area_m2"] == pytest.approx(3.0, rel=1e-3)
    assert np.allclose(r["inertia_kg_m2"], INERTIA, rtol=1e-3)


@pytest.mark.parametrize("kind", ["stl", "obj", "ply"])
def test_mesh_files_use_the_chosen_units(kind):
    data = as_bytes(box(1000.0, kind))
    check_box(cad.inspect(f"lander.{kind}", data, units="mm", mass=MASS))
    wrong = cad.inspect(f"lander.{kind}", data, units="m", mass=MASS)      # the wrong unit gives a warning
    assert wrong["size_m"][0] == pytest.approx(2000.0) and any("units" in w for w in wrong["warnings"])


@pytest.mark.parametrize("unit,scale", [("MILLI", 1000.0), ("CENTI", 100.0), ("", 1.0)])
def test_step_file_uses_its_own_units_and_axes(unit, scale):
    check_box(cad.inspect("Lander.STEP", step_box(*(SIZE * scale), unit=unit), mass=MASS))


def test_up_direction():
    for up, order in (("z", [0, 1, 2]), ("y", [0, 2, 1]), ("x", [2, 1, 0])):
        r = cad.inspect("a.stl", as_bytes(box()), units="m", up=up, mass=MASS)
        assert np.allclose(r["size_m"], SIZE[order], rtol=1e-6), up
        assert np.allclose(r["inertia_kg_m2"], INERTIA[order], rtol=1e-6), up
        assert r["volume_m3"] > 0                         # turned, not mirrored


def test_nothing_is_guessed():
    for kind in ("stl", "obj", "ply"):
        with pytest.raises(cad.CadError, match="units"):
            cad.inspect(f"a.{kind}", as_bytes(box(1.0, kind)))
    r = cad.inspect("a.stl", as_bytes(box()), units="m")
    assert r["inertia_kg_m2"] is None and r["density_kg_m3"] is None       # no mass, so no inertia
    assert not {"thrust", "max_thrust", "isp", "fuel_mass", "fuel"} & set(r)


def test_open_shape_has_no_mass_properties():
    m = trimesh.creation.box(SIZE)
    m.update_faces(np.arange(len(m.faces)) > 1)
    r = cad.inspect("a.stl", m.export(file_type="stl"), units="m", mass=MASS)
    assert not r["solid"] and r["inertia_kg_m2"] is None and r["leg_height_m"] is None
    assert r["size_m"] and any("closed solid" in w for w in r["warnings"])


def test_bad_files_are_refused():
    for name, data, kw in (("a.exe", b"x", {}), ("a.step", b"", {}), ("a.step", b"not a step file", {}),
                           ("a.glb", b"glTFgarbage", {}), ("a.stl", b"solid x\nendsolid x", {"units": "m"}),
                           ("a.stl", as_bytes(box()), {"units": "parsec"}), ("a.stl", as_bytes(box()), {"units": "m", "up": "w"}),
                           ("a.stl", as_bytes(box()), {"units": "m", "mass": -1.0}),
                           ("a.stl", as_bytes(box()), {"units": "m", "mass": float("nan")})):
        with pytest.raises(cad.CadError):
            cad.inspect(name, data, **kw)


def test_obj_cannot_read_other_files(tmp_path):
    secret = tmp_path / "secret.mtl"
    secret.write_text("newmtl hidden\nKd 1 0 0\n")
    data = f"mtllib {secret}\nusemtl hidden\n".encode() + as_bytes(box(1.0, "obj"))
    assert "hidden" not in str(cad.inspect("../../etc/a.obj", data, units="m"))


def test_preview_of_a_large_model_stays_small():
    m = trimesh.creation.icosphere(subdivisions=6)
    assert len(m.faces) > cad.PREVIEW_TRIANGLES
    p = cad.inspect("a.stl", m.export(file_type="stl"), units="m")["preview"]
    points, faces = np.array(p["points"]).reshape(-1, 3), np.array(p["faces"]).reshape(-1, 3)
    assert 1000 < len(faces) <= cad.PREVIEW_TRIANGLES and faces.max() < len(points)
    assert points[:, 2].min() == pytest.approx(0.0, abs=0.02) and np.ptp(points[:, 0]) == pytest.approx(2.0, rel=0.02)
