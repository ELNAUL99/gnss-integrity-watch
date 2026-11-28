import numpy as np

from gnss_watch import truth as T

HDR = """     3.04           OBSERVATION DATA    M                   RINEX VERSION / TYPE
  2890651.5843  1310295.1304  5513957.1076                  APPROX POSITION XYZ
        2.0352        0.0020        0.0046                  ANTENNA: DELTA H/E/N
                                                            END OF HEADER
"""


def test_parse_header():
    approx, hen = T.parse_header(HDR)
    assert np.allclose(approx, [2890651.5843, 1310295.1304, 5513957.1076])
    assert hen == (2.0352, 0.002, 0.0046)


def test_antenna_offset_is_up_by_delta_h():
    m = np.array([2890651.0, 1310295.0, 5513957.0])
    a = T.apply_antenna(m, (2.0, 0.0, 0.0))
    up = T.enu_to_ecef_rot(m)[2]
    assert abs(np.linalg.norm(a - m) - 2.0) < 1e-9
    assert np.dot(a - m, up) > 1.999          # straight up, not sideways


def test_official_preferred_over_header():
    xyz, src = T.station_truth("METG00FIN", HDR)
    assert src == "EPN official"
    # header position is ~2.1 m off the official antenna position
    approx, hen = T.parse_header(HDR)
    assert np.linalg.norm(xyz - T.apply_antenna(approx, hen)) > 1.0


def test_header_fallback_for_unknown_station():
    xyz, src = T.station_truth("ZZZZ00XXX", HDR)
    assert src == "header"
