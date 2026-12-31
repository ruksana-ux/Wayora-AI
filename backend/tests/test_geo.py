from app.geo import haversine_m, distance_to_route_m
from app.schemas import Coordinate

def test_same_point_zero():
    p=Coordinate(lat=12.9716,lng=77.5946)
    assert haversine_m(p,p) == 0

def test_point_near_route():
    route=[Coordinate(lat=12.0,lng=77.0),Coordinate(lat=12.0,lng=77.01)]
    p=Coordinate(lat=12.0001,lng=77.005)
    assert distance_to_route_m(p,route) < 20

def test_point_far_from_route():
    route=[Coordinate(lat=12.0,lng=77.0),Coordinate(lat=12.0,lng=77.01)]
    p=Coordinate(lat=12.01,lng=77.005)
    assert distance_to_route_m(p,route) > 900
