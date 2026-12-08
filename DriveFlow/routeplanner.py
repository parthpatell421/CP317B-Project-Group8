import urllib.request
import urllib.parse
import json 

# Retrieve online data

def get_data(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "DriveFlowRoutePlanner/1.0"}
    )

    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


# Convert location into coordinates

def get_coordinates(location):

    query = urllib.parse.urlencode({
        "q": location,
        "format": "json",
        "limit": 1
    })

    url = "https://nominatim.openstreetmap.org/search?" + query

    data = get_data(url)

    if not data:
        raise ValueError("Location could not be found.")

    latitude = float(data[0]["lat"])
    longitude = float(data[0]["lon"])

    return latitude, longitude


# Calculate driving distance and duration

def get_route(start, destination):

    start_lat, start_lon = get_coordinates(start)
    end_lat, end_lon = get_coordinates(destination)

    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{start_lon},{start_lat};{end_lon},{end_lat}"
        "?overview=false"
    )

    data = get_data(url)

    if data["code"] != "Ok" or not data["routes"]:
        raise ValueError("Driving route could not be found.")

    distance = data["routes"][0]["distance"] / 1000
    duration = data["routes"][0]["duration"] / 3600

    return round(distance, 2), round(duration, 2)

# Retrieve current weather conditions

def get_weather(destination):

    latitude, longitude = get_coordinates(destination)

    query = urllib.parse.urlencode({
        "latitude": latitude,
        "longitude": longitude,
        "current": "temperature_2m,weather_code",
        "timezone": "auto"
    })

    url = "https://api.open-meteo.com/v1/forecast?" + query

    data = get_data(url)

    temperature = data["current"]["temperature_2m"]
    weather_code = data["current"]["weather_code"]

    # Convert weather codes into conditions

    if weather_code in [71, 73, 75, 77, 85, 86]:
        weather = "snow"

    elif weather_code in [
        51, 53, 55, 61, 63, 65,
        80, 81, 82, 95, 96, 99
    ]:
        weather = "rain"

    elif weather_code in [0, 1, 2, 3]:
        weather = "clear"

    else:
        weather = "unknown"

    return weather, temperature

# DriveFlow RoutePlanner

vehicles = [
    {
        "name": "Toyota Corolla",
        "type": "Sedan",
        "price": 45,
        "range": 650,
        "awd": False,
        "winter_tires": False,
        "electric": False
    },
    {
        "name": "Toyota RAV4",
        "type": "SUV",
        "price": 75,
        "range": 700,
        "awd": True,
        "winter_tires": True,
        "electric": False
    },
    {
        "name": "Jeep Wrangler",
        "type": "SUV",
        "price": 95,
        "range": 550,
        "awd": True,
        "winter_tires": True,
        "electric": False
    },
    {
        "name": "Tesla Model 3",
        "type": "Electric",
        "price": 85,
        "range": 450,
        "awd": True,
        "winter_tires": False,
        "electric": True
    }
]

print("===== DriveFlow RoutePlanner =====")
print("\nAvailable Vehicles:\n")

for i, vehicle in enumerate(vehicles, start=1):
    print(f"{i}. {vehicle['name']} - ${vehicle['price']}/day")
    
# Customer vehicle selection

while True:
    try:
        choice = int(input("\nSelect a vehicle (1-4): "))

        if 1 <= choice <= len(vehicles):
            selected_vehicle = vehicles[choice - 1]
            break

        print("Invalid vehicle selection.")
    except ValueError:
        print("Please enter a valid number.")

# Collect journey information

print("\n===== Journey Information =====")

start = input("Enter starting location: ")
destination = input("Enter destination: ")
print("\nCalculating driving route...")

try:
    distance, duration = get_route(start, destination)

    print(f"Driving distance: {distance} km")
    print(f"Estimated driving time: {duration} hours")

except Exception as error:
    print(f"Unable to retrieve route: {error}")
    distance = float(input("Enter driving distance manually (km): "))

print("\nRetrieving destination weather...")

try:
    weather, temperature = get_weather(destination)

    print(f"Weather conditions: {weather.capitalize()}")
    print(f"Temperature: {temperature}°C")

    if weather == "unknown":
        print("Weather requires manual assessment.")
        weather = input("Weather (clear/rain/snow): ").lower()

except Exception as error:
    print(f"Unable to retrieve weather: {error}")
    weather = input("Weather (clear/rain/snow): ").lower()
terrain = input("Terrain (city/highway/mountain/unpaved): ").lower()

charging = input("EV charging stops available? (yes/no): ").lower()
border = input("Crossing an international border? (yes/no): ").lower()

# Display journey summary

print("\n===== Journey Summary =====")
print(f"Selected vehicle: {selected_vehicle['name']}")
print(f"Starting location: {start}")
print(f"Destination: {destination}")
print(f"Distance: {distance} km")
print(f"Weather: {weather}")
print(f"Terrain: {terrain}")
print(f"EV charging available: {charging}")
print(f"Cross-border travel: {border}")

# Vehicle compatibility algorithm

def assess_vehicle(vehicle, distance, weather, terrain, charging, border):

    score = 100
    warnings = []

    # Check winter driving conditions
    if weather == "snow":

        if not vehicle["winter_tires"]:
            score -= 35
            warnings.append("Winter tires are not equipped.")

        if not vehicle["awd"]:
            score -= 15
            warnings.append("All-wheel drive is recommended.")

    # Check rain conditions
    if weather == "rain":
        score -= 10
        warnings.append("Drive carefully in wet conditions.")

    # Check mountain terrain
    if terrain == "mountain" and not vehicle["awd"]:
        score -= 10
        warnings.append("Consider an AWD vehicle for mountain driving.")

    # Check unpaved roads
    if terrain == "unpaved" and not vehicle["awd"]:
        score -= 25
        warnings.append("Vehicle may be unsuitable for unpaved roads.")

    # Check driving range
    if distance > vehicle["range"]:

        if vehicle["electric"]:

            if charging == "no":
                score -= 60
                warnings.append("Insufficient range without charging stops.")
            else:
                score -= 10
                warnings.append("Charging stops will be required.")

        else:
            score -= 10
            warnings.append("Refuelling stops will be required.")

    # Check international travel
    if border == "yes":
        warnings.append("Verify cross-border rental permissions.")

    # Prevent negative scores
    score = max(0, score)

    return score, warnings


# Assess the selected vehicle

score, warnings = assess_vehicle(
    selected_vehicle,
    distance,
    weather,
    terrain,
    charging,
    border
)

# Display assessment results

print("\n===== RoutePlanner Assessment =====")
print(f"Vehicle: {selected_vehicle['name']}")
print(f"Compatibility Score: {score}/100")

if score >= 90:
    print("Status: Highly Compatible")
elif score >= 70:
    print("Status: Compatible with Minor Concerns")
elif score >= 50:
    print("Status: Caution Advised")
else:
    print("Status: Not Recommended")

print("\nJourney Warnings:")

if warnings:
    for warning in warnings:
        print(f"- {warning}")
else:
    print("No compatibility concerns identified.")
    
# Recommend alternative vehicles

recommendations = []

for vehicle in vehicles:

    alternative_score, alternative_warnings = assess_vehicle(
        vehicle,
        distance,
        weather,
        terrain,
        charging,
        border
    )

    if vehicle != selected_vehicle and alternative_score > score:

        recommendations.append({
            "name": vehicle["name"],
            "price": vehicle["price"],
            "score": alternative_score,
            "warnings": alternative_warnings
        })

# Sort by highest compatibility and lowest price

recommendations.sort(
    key=lambda vehicle: (-vehicle["score"], vehicle["price"])
)

# Display recommendations

print("\n===== Recommended Alternatives =====")

if recommendations:

    for i, vehicle in enumerate(recommendations, start=1):

        print(f"\n{i}. {vehicle['name']}")
        print(f"Daily Price: ${vehicle['price']}")
        print(f"Compatibility Score: {vehicle['score']}/100")
        print(f"Compatibility Improvement: +{vehicle['score'] - score} points")

        if vehicle["warnings"]:
            print("Remaining Concerns:")

            for warning in vehicle["warnings"]:
                print(f"- {warning}")
        else:
            print("No compatibility concerns identified.")

    print(f"\nBest Alternative: {recommendations[0]['name']}")

else:
    print("No higher-scoring alternatives found.")