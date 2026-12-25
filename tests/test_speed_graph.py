from ui.components.speed_graph import SpeedGraph


def test_speed_graph_keeps_last_transfer_trace_and_reports_idle_speed(qapp):
    graph = SpeedGraph()
    graph.add_point(256)
    graph.add_point(512)
    graph.set_idle()

    assert graph.current_speed_kb == 0
    assert graph.peak_speed_kb == 512
    assert graph.average_speed_kb == 384
    assert graph.export_history()[-3:] == [256, 512, 0]


def test_speed_graph_restores_bounded_persisted_samples(qapp):
    graph = SpeedGraph()
    graph.set_history(["bad", -2, 1, 2, 3])

    assert graph.current_speed_kb == 0
    assert graph.peak_speed_kb == 3
    assert graph.average_speed_kb == 2
    assert graph.export_history()[-3:] == [1, 2, 3]
    assert len(graph.export_history()) == graph.SAMPLE_COUNT


def test_speed_graph_ignores_non_finite_samples(qapp):
    graph = SpeedGraph()
    graph.add_point(float("nan"))
    graph.add_point(float("inf"))

    assert graph.current_speed_kb == 0
    assert graph.peak_speed_kb == 0
