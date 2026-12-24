"""
tests.python.test_cli - Unit tests for CLI components, formatters, and terminal visualizers.

Copyright 2026 Convect Authors. All rights reserved.
SPDX-License-Identifier: Apache-2.0
"""

import contextlib
import csv
import io
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from cli.formatter import TableFormatter, SummaryStats
from cli.visualize import TerminalVisualizer
from cli.main import main


class TestCli(unittest.TestCase):

    def test_cluster_generation_honors_odd_sensor_counts(self) -> None:
        for count in (1, 4, 5):
            with self.subTest(count=count):
                result = subprocess.run(
                    [sys.executable, "-m", "cli.main", "generate", "--pattern", "cluster",
                     "--sensors", str(count), "--steps", "2"],
                    capture_output=True, text=True, check=True,
                )
                rows = list(csv.DictReader(io.StringIO(result.stdout)))
                ids = [row["sensor_id"] for row in rows]
                self.assertEqual(len(ids), 2 * count)
                self.assertEqual(len(set(ids)), count)
                self.assertEqual(ids[:count], ids[count:])
                for cluster, expected in ((1, (count + 1) // 2), (2, count // 2)):
                    self.assertEqual(sum(s.startswith(f"cluster_{cluster}_") for s in ids[:count]), expected)

    def test_geojson_ingest_keeps_the_generated_metric(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "observations.geojson")
            with patch("sys.argv", ["convect", "generate", "--format", "geojson",
                                    "--grid-rows", "2", "--grid-cols", "2",
                                    "--steps", "1", "--metric", "pressure", "-o", path]):
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(main(), 0)
            stdout = io.StringIO()
            with patch("sys.argv", ["convect", "ingest", path, "--format", "geojson",
                                    "--metric", "temperature", "--dry-run"]):
                with contextlib.redirect_stdout(stdout):
                    self.assertEqual(main(), 0)
            self.assertIn("pressure", stdout.getvalue())
            self.assertNotIn("temperature", stdout.getvalue())
            self.assertIn("4 valid readings, 0 rejected", stdout.getvalue())

    def test_map_separates_points_inside_a_microdegree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "survey.geojson"
            with contextlib.redirect_stderr(io.StringIO()):
                with patch("sys.argv", ["convect", "generate", "--format", "geojson",
                                        "--min-lat", "37.0", "--max-lat", "37.0000002",
                                        "--min-lon", "-122.0", "--max-lon", "-121.9999998",
                                        "--grid-rows", "2", "--grid-cols", "2",
                                        "--steps", "1", "-o", str(path)]):
                    self.assertEqual(main(), 0)
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                with patch("sys.argv", ["convect", "map", str(path), "--format", "geojson",
                                        "--width", "20", "--height", "5"]):
                    self.assertEqual(main(), 0)
            rows = [line[2:-2] for line in stdout.getvalue().splitlines()
                    if line.startswith("| ")]
            corners = "▒" + " " * 18 + "▒"
            self.assertEqual(rows, [corners, " " * 20, " " * 20, " " * 20, corners])
            self.assertIn("4 | Max Cell Density: 1", stdout.getvalue())

    def test_csv_map_preserves_points_inside_a_microdegree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "survey.csv"
            subprocess.run(
                [sys.executable, "-m", "cli.main", "generate", "--format", "csv",
                 "--min-lat", "37.0", "--max-lat", "37.0000002",
                 "--min-lon", "-122.0", "--max-lon", "-121.9999998",
                 "--grid-rows", "2", "--grid-cols", "2", "--steps", "1",
                 "-o", str(path)],
                capture_output=True, text=True, check=True,
            )
            with path.open() as observations:
                readings = list(csv.DictReader(observations))
            points = {(float(row["latitude"]), float(row["longitude"])) for row in readings}
            self.assertEqual(points, {
                (lat, lon) for lat in (37.0, 37.0000002) for lon in (-122.0, -121.9999998)
            })
            result = subprocess.run(
                [sys.executable, "-m", "cli.main", "map", str(path), "--format", "csv"],
                capture_output=True, text=True, check=True,
            )
            self.assertIn("4 | Max Cell Density: 1", result.stdout)

    def test_table_formatter(self) -> None:
        headers = ["Sensor ID", "Latitude", "Longitude", "Temp (C)"]
        rows = [
            ["alpha_01", "37.7749", "-122.4194", "18.5"],
            ["beta_02", "34.0522", "-118.2437", "22.1"],
        ]
        table = TableFormatter.format_table(headers, rows)
        self.assertIn("Sensor ID", table)
        self.assertIn("alpha_01", table)
        self.assertIn("+=", table)
        self.assertIn("+-", table)

    def test_empty_summary_has_the_same_schema_as_nonempty_summary(self) -> None:
        empty = SummaryStats.compute([])
        self.assertEqual(empty.keys(), SummaryStats.compute([42.0]).keys())
        self.assertEqual(empty["p99"], 0.0)

    def test_summary_stats(self) -> None:
        vals = [10.0, 20.0, 30.0, 40.0, 50.0]
        stats = SummaryStats.compute(vals)
        self.assertEqual(stats["count"], 5)
        self.assertAlmostEqual(stats["mean"], 30.0)
        self.assertAlmostEqual(stats["min"], 10.0)
        self.assertAlmostEqual(stats["max"], 50.0)
        self.assertAlmostEqual(stats["p50"], 30.0)

    def test_sparkline_width_must_be_positive_integer(self) -> None:
        for width in (0, -1, 1.5, True):
            with self.subTest(width=width):
                with self.assertRaisesRegex(ValueError, "positive integer"):
                    TerminalVisualizer.render_sparkline([1.0, 2.0], width=width)
        self.assertEqual(len(TerminalVisualizer.render_sparkline([1., 2.], width=1)), 1)

    def test_sparkline_renderer(self) -> None:
        series = [1.0, 2.0, 3.0, 4.0, 5.0, 8.0, 4.0, 2.0]
        spark = TerminalVisualizer.render_sparkline(series, width=10)
        self.assertEqual(len(spark), len(series))
        self.assertTrue(any(c in spark for c in TerminalVisualizer.SPARKLINE_TICKS))

    def test_spatial_density_map_renderer(self) -> None:
        points = [
            (37.5, -122.5), (37.5, -122.5), (37.8, -122.2),
            (37.1, -122.8), (37.9, -122.1),
        ]
        grid_map = TerminalVisualizer.render_spatial_density_map(
            points, min_lat=37.0, min_lon=-123.0, max_lat=38.0, max_lon=-122.0,
            width=20, height=8
        )
        self.assertIn("[+38.00N]", grid_map)
        self.assertIn("[+37.00S]", grid_map)
        self.assertIn("Total Indexed Points: 5", grid_map)

    def test_tile_partition_map_renderer(self) -> None:
        tiles = {
            0: [(37.0, -123.0, 37.5, -122.5)],
            1: [(37.5, -123.0, 38.0, -122.5)],
            2: [(37.0, -122.5, 37.5, -122.0)],
            3: [(37.5, -122.5, 38.0, -122.0)],
        }
        part_map = TerminalVisualizer.render_tile_partition_map(tiles, width=20, height=8)
        self.assertIn("Place Spatial Partition Map", part_map)
        self.assertIn("Places: [0, 1, 2, 3]", part_map)


if __name__ == "__main__":
    unittest.main()
