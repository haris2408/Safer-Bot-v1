import requests


def fetch_carrier(usdot):
    url = f'https://motus.dot.gov/api/carriers/{usdot}'

    headers = {
        'accept': 'application/json, text/plain, */*',
        'accept-language': 'en-US,en;q=0.9',
        'authorization': 'Bearer',
        'cache-control': 'no-cache, no-store, must-revalidate',
        'expires': '0',
        'pragma': 'no-cache',
        'priority': 'u=1, i',
        'referer': f'https://motus.dot.gov/customer/{usdot}/account',
        'sec-ch-ua': '"Not;A=Brand";v="8", "Chromium";v="150", "Google Chrome";v="150"',
        'sec-ch-ua-mobile': '?0',
        'sec-ch-ua-platform': '"macOS"',
        'sec-fetch-dest': 'empty',
        'sec-fetch-mode': 'cors',
        'sec-fetch-site': 'same-origin',
        'user-agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'
    }

    response = requests.get(url, headers=headers)
    response.raise_for_status()
    return response.json()


def _first_value(items, key):
    items = items or []
    primary = [i for i in items if i.get('primaryAddressFlag')]
    for item in primary + items:
        value = (item.get(key) or '').strip()
        if value:
            return value
    return ''


def _address(locations):
    locations = locations or []
    primary = [loc for loc in locations if loc.get('primaryAddressFlag')]
    for loc in primary + locations:
        street = ', '.join(
            part.strip() for part in (loc.get('addressLine1'), loc.get('addressLine2')) if part and part.strip()
        )
        city_state = ' '.join(
            part.strip() for part in (loc.get('state'), loc.get('zipCode')) if part and part.strip()
        )
        parts = [p for p in (street, (loc.get('city') or '').strip(), city_state) if p]
        if parts:
            return ', '.join(parts)
    return ''


def get_carrier_info(usdot):
    """Return legal name, address, phone, email and officers from one Motus call."""
    data = fetch_carrier(usdot)
    return {
        'legal_name': (data.get('entityName') or '').strip(),
        'address': _address(data.get('locations')),
        'phone': _first_value(data.get('phoneNumbers'), 'phoneNumber'),
        'email': _first_value(data.get('emailAddresses'), 'emailAddress'),
        'officers': _officer_names(data),
    }


def get_officer_names(usdot):
    return _officer_names(fetch_carrier(usdot))


def _officer_names(data):
    names = []
    for officer in data.get('entityOfficers') or []:
        parts = [
            officer.get('firstName'),
            officer.get('middleName'),
            officer.get('lastName'),
        ]
        full_name = ' '.join(part.strip() for part in parts if part and part.strip())
        if full_name:
            names.append(full_name)
    return ' | '.join(names)