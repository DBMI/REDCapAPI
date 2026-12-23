"""
Module: contains class REDCapInterface, providing a wrapper around the REDCap API.
"""

import configparser
import json
import math
import os.path
from datetime import datetime
from enum import Enum

import pandas
import requests
from redcaputilities.my_logging import setup_logging
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class DataRequest(Enum):
    Expanded = 1
    RecordsOnly = 2
    Standard = 3
    Velos = 4


class REDCapInterface:
    """
    Wrapper class around the REDCap API.

    ...

    Attributes
    ----------
    no public attributes

    Methods (starting in CRUD order)
    -------
    create(data_records)
        Inserts new records from a dict, list of dicts or a dataframe.
        Assumes user has included the study_id in each new record.
    retrieve()
        When called without argument, retrieves ALL the records in the database.
    retrieve(record_numbers)
        When called with either a single record number or a list of numbers,
        retrieves those records.
    delete(record_number)
        Deletes the data record at the specified study_id value.
    exists(record_number)
        Returns whether the specified record number exists in the database.
    last_record_number()
        Returns the highest study_id value present in the database.
    next_record_number()
        Returns the next unused study_id value; used in creating new record.
    version()
        Returns the version number of the REDCap API in use.
    """

    def __init__(
        self,
        backoff_factor: float = 2.0,
        chunk_size: int = 10000,
        isdev: bool = False,
        max_retries: int = 1,
        test_mode: bool = False,
        timeout_sec: int = 120,
    ):
        """
        Create instance of `REDCapInterface` class.

        Assumes using production data, but can be created with isdev=True to
        point to the development database.
        Gets database token from "F:\\dbmi.data\redcap_refresh\\config.key"

        Parameters
        ----------
        chunk_size: int, optional
            How many records to request in each gulp. (default: 10000)

        isdev : bool, optional
            Set to True when using development database (default is False)

        max_retries : int

        test_mode: bool, optional
            If True, skips reading the config file
            because REDCap database keys not required in CI/CD tests.

        timeout_sec : int, optional
            How long to wait (in seconds) for reponse (default: 10 sec)

        Return
        -------
        none; Instantiates object

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> production_redcap_interface_object = REDCapInterface()
        >>> development_redcap_interface_object = REDCapInterface(isdev=True)
        """
        self.__log = setup_logging(log_filename="redcap_api.log")
        self.__log.info("REDCapInterface object instantiated.")
        self.__api_uri: str | None = None
        self.__capmc_token: str | None = None
        self.__chunk_size: int = chunk_size
        self.__isdev = isdev
        self.__session: requests.Session = self.__create_retry_session(
            max_retries, backoff_factor
        )
        self.__timeout_sec = timeout_sec

        if test_mode:
            self.__api_uri = r"https://redcap.ucsd.edu/api/"
        else:
            self.__read_config_file()

        if self.__isdev and not self.__known_test_record_present():  # pragma: no cover
            self.__log.exception(
                "Unable to find known test record. "
                "You might not be connected to the DEV database."
            )
            raise RuntimeError(
                "WARNING! Unable to find known test record. "
                "You might not be connected to the DEV database."
            )

        # Lets all methods know that we're talking to the correct database.
        self.__valid = True

    def __build_data_pull(
        self,
        record_numbers: list | None,
        data_request: DataRequest = DataRequest.Standard,
    ) -> dict:
        """
        Assemble dict used when retrieving data records.

        Parameters
        ----------
        record_numbers : list Optional
            default is None (to retrieve ALL records)
        data_request : DataRequest, optional
            How many fields do you want?
                Standard (default):
                    returns study_id, dob, primary_consent_date,
                    core_participant_date, date_of_last_activity
                Expanded:
                    returns ALL fields (this is probably too big
                    if also requesting ALL the records)
                Velos:
                    entered_velos, mrn, study_id, time_visit_ended, type_of_draw

        Return
        ------
        dict
        """
        # NOT specifying the "fields" list ==> give me ALL the fields.
        pull_dict = {
            "token": self.__capmc_token,
            "content": "record",
            "format": "json",
            "type": "flat",
            "csvDelimiter": "",
            "rawOrLabel": "raw",
            "rawOrLabelHeaders": "raw",
            "exportCheckboxLabel": "false",
            "exportSurveyFields": "false",
            "exportDataAccessGroups": "false",
            "returnFormat": "json",
        }

        if data_request == DataRequest.Standard:
            pull_dict["fields[0]"] = "study_id"
            pull_dict["fields[1]"] = "mrn"
            pull_dict["fields[2]"] = "first_name"
            pull_dict["fields[3]"] = "last_name"
            pull_dict["fields[4]"] = "street_address_line_1"
            pull_dict["fields[5]"] = "street_address_line_2"
            pull_dict["fields[6]"] = "city"
            pull_dict["fields[7]"] = "state"
            pull_dict["fields[8]"] = "zip_code"
            pull_dict["fields[9]"] = "email_address"
            pull_dict["fields[10]"] = "phone_number"
            pull_dict["fields[11]"] = "dob"
            pull_dict["fields[12]"] = "death_datetime"
            pull_dict["fields[13]"] = "ethnicity"
            pull_dict["fields[14]"] = "race"
            pull_dict["fields[15]"] = "sex"
            pull_dict["fields[16]"] = "primary_consent_date"
            pull_dict["fields[17]"] = "core_participant_date"
            pull_dict["fields[18]"] = "date_of_last_activity"
            pull_dict["fields[19]"] = "date_added"
            pull_dict["fields[20]"] = "duplicate_record___yes"
            pull_dict["fields[21]"] = "appointment_clinic"
            pull_dict["fields[22]"] = "appointment_date"
            pull_dict["fields[23]"] = "appointment_time"
            pull_dict["fields[24]"] = "hpi_score"
            pull_dict["fields[25]"] = "hpi_percentile"
            pull_dict["fields[26]"] = "initial_outreach_date"
            pull_dict["fields[27]"] = "initial_outreach_means"
            pull_dict["fields[28]"] = "contact_1_date_time"
            pull_dict["fields[29]"] = "preferred_language"
            pull_dict["fields[30]"] = "physician"
        elif data_request == DataRequest.Velos:
            pull_dict["fields[0]"] = "study_id"
            pull_dict["fields[1]"] = "mrn"
            pull_dict["fields[2]"] = "entered_velos"
            pull_dict["fields[3]"] = "time_visit_ended"
            pull_dict["fields[4]"] = "type_of_draw"
        elif data_request == DataRequest.RecordsOnly:
            pull_dict["fields[0]"] = "study_id"

        if (
            record_numbers is not None
            and isinstance(record_numbers, list)
            and len(record_numbers) > 0
        ):
            # Insert into the dictionary a key for each desired record number.
            record_count = 0

            for record_number in record_numbers:
                record_name = f"records[, {record_count}, ]"
                pull_dict[record_name] = record_number
                record_count += 1

        return pull_dict

    def __build_log_pull(
        self,
        record_number: int | None = None,
        begin_time: datetime | None = None,
    ) -> dict:
        """
        Assemble dict used when retrieving log record.

        Parameters
        ----------
        record_number: int | None
        begin_time: datetime | None

        Return
        ------
        dict
        """
        pull_dict = {
            "token": self.__capmc_token,
            "content": "log",
            "format": "json",
            "logtype": "record",
        }

        if record_number:
            pull_dict["record"] = str(record_number)

        if begin_time:
            pull_dict["beginTime"] = begin_time.strftime("%Y-%m-%d %H:%M")

        return pull_dict

    def close(self) -> None:
        """Cleanly closes the underlying HTTP connection pool."""
        self.__session.close()

    def create(
        self, data_records: dict | pandas.DataFrame, overwrite: bool = False
    ) -> bool:
        """
        Insert new records into database.

        Parameters
        ----------
        data_records : dict, dataframe
            Must contain the new study_id desired.
        overwrite : bool
            Overwrite data with nulls? Default: false

        Return
        ------
        bool

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> redcap_interface_object = REDCapInterface()
        >>> new_data = {
        >>> 'study_id': '12345',
        >>> 'name': "Patient's Name",
        >>> 'mrn': '000000', ...}
        >>> redcap_interface_object.create(new_data)
        """
        if not self.__valid:  # pragma: no cover
            return False

        if data_records is None:
            return False

        if isinstance(data_records, dict):
            data_records_list = [data_records]
        elif isinstance(data_records, pandas.DataFrame):
            data_records_list = data_records.to_dict("records")
        else:
            return False

        # Remove fields containing no info.
        data_records_list = list(map(self.__discard_empty_fields, data_records_list))
        next_study_id = self.next_record_number()

        # Ensure 'study_id' is included.
        for index, record in enumerate(data_records_list):
            if "study_id" not in record:
                record["study_id"] = next_study_id + index
                data_records_list[index] = record

        # JSONify
        data = json.dumps(data_records_list)

        fields: dict = {
            "token": self.__capmc_token,
            "content": "record",
            "format": "json",
            "type": "flat",
            "data": data,
        }

        # Set overwrite behavior.
        if overwrite:
            fields["overwriteBehavior"] = "overwrite"

        response = requests.post(
            self.__api_uri, data=fields, timeout=self.__timeout_sec
        )

        if not isinstance(response, requests.Response):
            self.__log.error("Unable to create records; no 'response' object.")
            return False

        if response.status_code != 200:
            self.__log.error("Unable to create records because: '%s'.", response.text)
            return False

        return True

    def __create_retry_session(
        self, max_retries: int, backoff_factor: float
    ) -> requests.Session:
        """Creates a persistent session configured to retry POST requests on connection
        /server errors."""
        session: requests.Session = requests.Session()

        retry_strategy: Retry = Retry(
            total=max_retries,
            connect=max_retries,  # Retry on connection failures
            # (like RemoteDisconnected)
            read=max_retries,  # Retry if the server drops mid-response
            status=max_retries,  # Retry on bad HTTP status codes
            backoff_factor=backoff_factor,  # Waits 2s, 4s, 8s between retries
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=[
                "POST"
            ],  # Required: urllib3 does not retry POST by default
            raise_on_status=False,
        )

        adapter: HTTPAdapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    def delete(self, record_number: int) -> bool:
        """
        Insert new records into database.

        Parameters
        ----------
        record_number : int
            The study_id of the record to delete.

        Return
        ------
        bool

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> redcap_interface_object = REDCapInterface()
        >>> redcap_interface_object.delete(12345)
        """
        if not self.__valid:  # pragma: no cover
            return False

        if not isinstance(record_number, int):
            return False

        fields: dict = {
            "token": self.__capmc_token,
            "action": "delete",
            "content": "record",
            "records[0]": record_number,
        }

        response = requests.post(
            self.__api_uri, data=fields, timeout=self.__timeout_sec
        )
        return response is not None and response.status_code == 200

    def __discard_empty_fields(self, input_dict: dict) -> dict:
        """Trim dict keys with empty or nan values.

        Parameters
        ----------
        input_dict : dict

        Return
        ------
        input_trimmed : dict
        """
        if input_dict is None or not isinstance(input_dict, dict):
            self.__log.exception("Input 'input_dict' is not an int.")
            raise TypeError("Input 'input_dict' is not an int.")

        input_trimmed = {}

        for key, value in input_dict.items():
            if value is not None:
                if isinstance(value, str) and value != "NaN":
                    input_trimmed[key] = value
                    continue

                if isinstance(value, (int, float)) and not math.isnan(value):
                    input_trimmed[key] = str(value)

        return input_trimmed

    def exists(self, record_number: int) -> bool:
        """
        See if given record number exists in the database.

        Parameters
        ----------
        record_number : int
            The value of the study_id field in the desired record.

        Return
        ------
        bool
            Was that record_number found?

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> redcap_interface_object = REDCapInterface()
        >>>
        >>> if redcap_interface_object.exists(record_number): ...
        """
        if not self.__valid:  # pragma: no cover
            return False

        if isinstance(record_number, int):
            data_pull = self.__build_data_pull([record_number])
        else:
            self.__log.exception("Input 'record_number' is not an int.")
            raise TypeError("Input 'record_number' is not an int.")

        response = requests.post(
            self.__api_uri, data=data_pull, verify=True, timeout=self.__timeout_sec
        )

        try:
            return response.status_code == 200 and "study_id" in response.text
        except RuntimeError:  # pragma: no cover
            return False

    # Check for the presence of a known test record
    # to be doubly sure we're connected to DEV_CAPMC_RECRUITMENT.
    def __known_test_record_present(self) -> bool:
        """
        Check if the known record inserted into the development database is present.

        If present, this confirms that we are connected to the development
        (and not the production) database.

        Return
        -------
        bool
        """
        test_record_number = 6393740  # pragma: no cover
        record = self.retrieve(test_record_number)

        if (
            record is None
            or not isinstance(record, pandas.DataFrame)
            or "first_name" not in record
            or "last_name" not in record
        ):  # pragma: no cover
            self.__log.exception(
                "Unable to retrieve known test record. "
                "You might not be connected to the DEV database."
            )
            raise RuntimeError(
                "Unable to retrieve known test record. "
                "You might not be connected to the DEV database."
            )

        record0 = record.iloc[0]
        first_name_ck = bool(record0.first_name == "TESTER")
        last_name_ck = bool(record0.last_name == "TESTDATA")
        return first_name_ck and last_name_ck

    def last_record_number(
        self, except_for: int | list | None = None, number_desired: int = 1
    ) -> int | list:
        """
        Lookup the highest record number (study_id) present in the database.

        Parameters
        ----------
        except_for : int, list or None
            Record numbers to skip over.
        number_desired : int, optional
            How many numbers to return. default is 1

        Return
        -------
        int or list of ints

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> redcap_interface_object = REDCapInterface()
        >>> highest_record_number_in_use = redcap_interface_object.last_record_number()
        """
        last_valid_record_number = self.next_record_number() - 1
        valid_record_numbers_found: list[int] = []

        if except_for is not None:
            if isinstance(except_for, int):
                except_for = [except_for]
            elif not isinstance(except_for, list):  # pragma: no cover
                self.__log.exception("Argument 'except_for' is neither int nor list.")
                raise TypeError("Argument 'except_for' is neither int nor list.")
        else:
            except_for = [None]

        while len(valid_record_numbers_found) < number_desired:
            while (
                not self.exists(last_valid_record_number)
                or last_valid_record_number in except_for
            ):
                if last_valid_record_number > 0:
                    last_valid_record_number -= 1
                else:  # pragma: no cover
                    self.__log.exception("Unable to find any valid record numbers.")
                    raise RuntimeError("Unable to find any valid record numbers.")

            except_for.append(last_valid_record_number)
            valid_record_numbers_found.append(last_valid_record_number)

        if len(valid_record_numbers_found) == 1:
            return valid_record_numbers_found[0]

        return valid_record_numbers_found

    def pull_all_record_numbers(self) -> list[int]:
        """
        Get all the record numbers.

        Return
        ------
        record_numbers: list[int]
        """
        record_numbers: list[int] = []
        data_pull: dict = self.__build_data_pull(
            data_request=DataRequest.RecordsOnly, record_numbers=[]
        )

        self.__log.info("Requesting REDCap record numbers.")
        response = requests.post(
            self.__api_uri, data=data_pull, verify=True, timeout=self.__timeout_sec
        )

        try:
            if (
                not response
                or response.status_code != 200
                or "study_id" not in response.text
            ):
                self.__log.info("No response in query for all record numbers.")

                return record_numbers
        except TypeError as error:  # pragma: no cover
            self.__log.exception("Unable to parse query response.")
            raise RuntimeError("Unable to parse query response.") from error

        returned_data: dict = response.json()

        try:
            record_numbers = [int(d["study_id"]) for d in returned_data]
        except KeyError as error:
            self.__log.exception("'study_id' is missing from returned dictionary.")
            raise RuntimeError(
                "'study_id' is missing from returned dictionary."
            ) from error

        self.__log.info("Received %d record numbers.", len(record_numbers))
        return record_numbers

    def next_record_number(self) -> int:
        """
        Lookup next available record number.

        Used when creating a new record.

        Return
        ------
        int

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> redcap_interface_object = REDCapInterface()
        >>> new_record_number = redcap_interface_object.next_record_number()
        """
        fields: dict = {
            "token": self.__capmc_token,
            "content": "generateNextRecordName",
        }

        response = requests.post(
            self.__api_uri, data=fields, timeout=self.__timeout_sec
        )

        if response is None or response.status_code != 200:  # pragma: no cover
            self.__log.exception("Unable to query for next record number.")
            raise RuntimeError("Unable to query for next record number.")

        try:
            return int(response.text)
        except TypeError as error:  # pragma: no cover
            self.__log.exception("Unable to parse next record number.")
            raise RuntimeError("Unable to parse next record number.") from error

    def __read_config_file(self) -> None:
        env_var_name: str

        if self.__isdev:
            env_var_name = "REDCAP_DEV_KEY"
        else:
            env_var_name = "REDCAP_KEY"

        config_str_raw: str = os.getenv(env_var_name)

        if not config_str_raw:
            self.__log.exception(
                'Unable to find environment variable "' + env_var_name + '".'
            )
            raise RuntimeError(
                'Unable to find environment variable "' + env_var_name + '".'
            )

        # We saved a small config file WITHOUT newlines
        # --the new ines need to be reconstituted here.
        config_str: str = config_str_raw.replace("\\n", "\n")

        config = configparser.ConfigParser()
        config.read_string(config_str)
        self.__api_uri = config.get("API", "API_URL")
        self.__capmc_token = config.get("CAPMC", "CAPMC_TOKEN")

    def report(self, report_id: int | str) -> pandas.DataFrame:
        """Pulls an existing report from REDCap.

        Parameters
        ----------
        report_id : int | str

        Returns
        -------
        dataframe : pandas.DataFrame
        """
        report_id_str: str

        if isinstance(report_id, int):
            report_id_str = str(report_id)
        elif isinstance(report_id, str):
            report_id_str = report_id
        else:
            raise TypeError("Argument 'report_id' is neither str nor int.")

        df: pandas.DataFrame = pandas.DataFrame()

        if not self.__valid:  # pragma: no cover
            return df

        fields: dict = {
            "token": self.__capmc_token,
            "content": "report",
            "report_id": report_id_str,
            "format": "json",
        }

        response = requests.post(
            self.__api_uri, data=fields, verify=True, timeout=self.__timeout_sec
        )

        if (
            not isinstance(response, requests.Response) or response.status_code != 200
        ):  # pragma: no cover
            self.__log.exception("Unable to query REDCap API for report.")
            raise RuntimeError("Unable to query REDCap API for report.")

        df = pandas.json_normalize(response.json())
        self.__log.info("Received %d records.", len(df))
        return df

    def retrieve(
        self,
        record_numbers: int | list | None = None,
        data_request: DataRequest = DataRequest.Standard,
    ) -> pandas.DataFrame:
        """
        Get particular record(s) or all the records.

        Parameters
        ----------
        record_numbers : int or list, optional
            If specified, returns just that/those record(s).
            If None or unspecified, returns all the records. default is None
        data_request : DataRequest, optional
            How many fields do you want?
                Standard (default):
                    returns study_id, dob, primary_consent_date,
                    core_participant_date, date_of_last_activity
                Expanded:
                    returns ALL fields (this is probably too big
                    if also requesting ALL the records)
                Velos:
                    entered_velos, mrn, study_id, time_visit_ended, type_of_draw

        Return
        ------
        dataframe

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> redcap_interface_object = REDCapInterface()
        >>> df_all = redcap_interface_object.retrieve()
        >>> df_selected = redcap_interface_object.retrieve([1234, 2345])
        """
        df = pandas.DataFrame()

        if record_numbers is None:
            # Pulling ALL the records will cause an out-of-memory error on the server.
            # So break up the request into chunks.
            all_record_numbers: list[int] = self.pull_all_record_numbers()

            for start_index in range(0, len(all_record_numbers), self.__chunk_size):
                end_index: int = start_index + self.__chunk_size
                selected_record_numbers: list[int] = all_record_numbers[
                    start_index:end_index
                ]
                selected_df: pandas.DataFrame = self.retrieve(
                    selected_record_numbers, data_request
                )
                df = pandas.concat([df, selected_df])

            return df
        else:
            if isinstance(record_numbers, int):
                record_numbers = [record_numbers]
            elif not isinstance(record_numbers, list):
                return df

        data_pull = self.__build_data_pull(record_numbers, data_request=data_request)
        self.__log.info("Requesting REDCap data.")
        response = requests.post(
            self.__api_uri, data=data_pull, verify=True, timeout=self.__timeout_sec
        )

        try:
            if (
                not response
                or response.status_code != 200
                or "study_id" not in response.text
            ):
                if record_numbers is None:
                    self.__log.info("No response in query for all records.")
                elif isinstance(record_numbers, list):
                    self.__log.info(
                        "No response in query for list of %d records.",
                        len(record_numbers),
                    )
                else:
                    self.__log.info(
                        "No response in query for record %d.", record_numbers
                    )

                return df
        except TypeError as error:  # pragma: no cover
            self.__log.exception("Unable to parse query response.")
            raise RuntimeError("Unable to parse query response.") from error

        df = pandas.json_normalize(response.json())
        self.__log.info("Received %d records.", len(df))
        return df

    def retrieve_log(
        self, record_number: int | None = None, begin_time: datetime | None = None
    ) -> pandas.DataFrame:
        """
        Get change log for particular record.

        Parameters
        ----------
        record_number : int | None (if None, requests logs for ALL patients)
        begin_time : datetime | None

        Return
        ------
        dataframe

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> redcap_interface_object = REDCapInterface()
        >>> df_all = redcap_interface_object.retrieve_log(1234)
        """
        df = pandas.DataFrame()
        self.__log.info("Requesting REDCap log data.")
        data_pull: dict = self.__build_log_pull(record_number, begin_time)
        response = self.__session.post(
            self.__api_uri, data=data_pull, timeout=self.__timeout_sec
        )

        try:
            if (
                not response
                or response.status_code != 200
                or "timestamp" not in response.text
            ):
                self.__log.info(f"No response in log query for record {record_number}.")
                return df
        except TypeError as error:  # pragma: no cover
            self.__log.exception("Unable to parse query response.")
            raise RuntimeError("Unable to parse query response.") from error

        df = pandas.json_normalize(response.json())
        self.__log.info("Received %d records.", len(df))
        return df

    def version(self) -> str:
        """
        Ask REDCap API for its software version number.

        Return
        ------
        str

        Examples
        --------
        >>> from src.redcapapi import REDCapInterface
        >>>
        >>>
        >>> redcap_interface_object = REDCapInterface()
        >>> print(f"Version = {redcap_interface_object.version()}")
        """
        fields: dict = {"token": self.__capmc_token, "content": "version"}
        response = requests.post(
            self.__api_uri, data=fields, verify=True, timeout=self.__timeout_sec
        )

        if (
            not isinstance(response, requests.Response) or response.status_code != 200
        ):  # pragma: no cover
            self.__log.exception("Unable to query REDCap API for version.")
            raise RuntimeError("Unable to query REDCap API for version.")

        try:
            return str(response.text)
        except TypeError as error:  # pragma: no cover
            self.__log.exception("Unable to parse query response.")
            raise RuntimeError("Unable to parse query response.") from error


if __name__ == "__main__":  # pragma: no cover
    REDCap_object = REDCapInterface(isdev=True)
