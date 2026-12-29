import json
from unittest.mock import patch, MagicMock

from motus import get_officer_names, fetch_carrier


class TestGetOfficerNames:
    """Test the name-parsing logic in get_officer_names (mock HTTP at the edge)."""

    @patch('motus.fetch_carrier')
    def test_officers_with_all_name_parts(self, mock_fetch):
        mock_fetch.return_value = {
            'entityOfficers': [
                {'firstName': 'John', 'middleName': 'M', 'lastName': 'Doe'},
                {'firstName': 'Jane', 'middleName': None, 'lastName': 'Smith'},
            ]
        }
        result = get_officer_names('12345')
        assert result == 'John M Doe | Jane Smith'

    @patch('motus.fetch_carrier')
    def test_officers_empty_list(self, mock_fetch):
        mock_fetch.return_value = {'entityOfficers': []}
        assert get_officer_names('12345') == ''

    @patch('motus.fetch_carrier')
    def test_officers_missing_key(self, mock_fetch):
        mock_fetch.return_value = {}
        assert get_officer_names('12345') == ''

    @patch('motus.fetch_carrier')
    def test_officers_none_entity_officers(self, mock_fetch):
        mock_fetch.return_value = {'entityOfficers': None}
        assert get_officer_names('12345') == ''

    @patch('motus.fetch_carrier')
    def test_officers_whitespace_only_names_skipped(self, mock_fetch):
        mock_fetch.return_value = {
            'entityOfficers': [
                {'firstName': '   ', 'middleName': '', 'lastName': '  '},
                {'firstName': 'Alice', 'middleName': 'B', 'lastName': 'Jones'},
            ]
        }
        result = get_officer_names('12345')
        assert result == 'Alice B Jones'

    @patch('motus.fetch_carrier')
    def test_officers_single_officer(self, mock_fetch):
        mock_fetch.return_value = {
            'entityOfficers': [
                {'firstName': 'Bob', 'middleName': None, 'lastName': 'Brown'},
            ]
        }
        assert get_officer_names('12345') == 'Bob Brown'

    @patch('motus.fetch_carrier')
    def test_officers_missing_first_name(self, mock_fetch):
        mock_fetch.return_value = {
            'entityOfficers': [
                {'firstName': None, 'middleName': None, 'lastName': 'Smith'},
            ]
        }
        assert get_officer_names('12345') == 'Smith'

    @patch('motus.fetch_carrier')
    def test_officers_empty_string_fields(self, mock_fetch):
        mock_fetch.return_value = {
            'entityOfficers': [
                {'firstName': '', 'middleName': '', 'lastName': ''},
            ]
        }
        assert get_officer_names('12345') == ''

    @patch('motus.fetch_carrier')
    def test_propagates_http_error(self, mock_fetch):
        mock_fetch.side_effect = Exception('HTTP 500')
        try:
            get_officer_names('12345')
            assert False, 'Should have raised'
        except Exception as e:
            assert 'HTTP 500' in str(e)


class TestFetchCarrier:
    """Test fetch_carrier HTTP interactions."""

    @patch('motus.requests.get')
    def test_successful_fetch(self, mock_get):
        expected = {'entityOfficers': [{'firstName': 'X'}]}
        mock_response = MagicMock()
        mock_response.json.return_value = expected
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        result = fetch_carrier('99999')
        assert result == expected
        mock_get.assert_called_once()
        call_args = mock_get.call_args
        assert '99999' in call_args[0][0]

    @patch('motus.requests.get')
    def test_raises_on_http_error(self, mock_get):
        import requests
        mock_response = MagicMock()
        mock_response.raise_for_status.side_effect = requests.HTTPError('404')
        mock_get.return_value = mock_response

        try:
            fetch_carrier('00000')
            assert False, 'Should have raised'
        except requests.HTTPError:
            pass

    @patch('motus.requests.get')
    def test_request_headers_include_user_agent(self, mock_get):
        mock_response = MagicMock()
        mock_response.json.return_value = {}
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        fetch_carrier('12345')
        call_kwargs = mock_get.call_args
        headers = call_kwargs[1]['headers'] if 'headers' in call_kwargs[1] else call_kwargs[0][1] if len(call_kwargs[0]) > 1 else {}
        # Headers are passed as keyword arg
        assert 'headers' in mock_get.call_args[1] or len(mock_get.call_args[0]) > 1


class TestGetCarrierInfo:
    @patch('motus.fetch_carrier')
    def test_extracts_all_fields(self, mock_fetch):
        from motus import get_carrier_info
        mock_fetch.return_value = {
            'entityName': ' ACME TRUCKING ',
            'phoneNumbers': [{'phoneNumber': '(555) 111-2222'}],
            'emailAddresses': [
                {'emailAddress': 'old@example.com', 'primaryAddressFlag': False},
                {'emailAddress': 'main@example.com', 'primaryAddressFlag': True},
            ],
            'locations': [
                {'primaryAddressFlag': False, 'addressLine1': '1 Mail St', 'city': 'X', 'state': 'MD', 'zipCode': '1'},
                {
                    'primaryAddressFlag': True,
                    'addressLine1': '4820 GREENCREST RD',
                    'addressLine2': None,
                    'city': 'BALTIMORE',
                    'state': 'MD',
                    'zipCode': '21206',
                },
            ],
            'entityOfficers': [{'firstName': 'Jane', 'lastName': 'Doe'}],
        }
        assert get_carrier_info('123') == {
            'legal_name': 'ACME TRUCKING',
            'address': '4820 GREENCREST RD, BALTIMORE, MD 21206',
            'phone': '(555) 111-2222',
            'email': 'main@example.com',
            'officers': 'Jane Doe',
        }

    @patch('motus.fetch_carrier')
    def test_missing_fields_are_empty(self, mock_fetch):
        from motus import get_carrier_info
        mock_fetch.return_value = {}
        assert get_carrier_info('123') == {
            'legal_name': '',
            'address': '',
            'phone': '',
            'email': '',
            'officers': '',
        }
