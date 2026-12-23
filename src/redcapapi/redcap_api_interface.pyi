import logging
from datetime import datetime
from enum import Enum

import pandas
import requests

class DataRequest(Enum):
    Expanded = 1
    RecordsOnly = 2
    Standard = 3
    Velos = 4

class REDCapInterface:
    __api_uri: str
    __capmc_token: str
    __chunk_size: int
    __isdev: bool
    __log: logging.Logger
    __session: requests.Session
    __timeout_sec: int
    __valid: bool

    def __init__(
        self,
        backoff_factor: float,
        chunk_size: int,
        isdev: bool,
        max_retries: int,
        test_mode: bool,
        timeout_sec: int,
    ) -> None: ...
    def __build_data_pull(
        self,
        record_numbers: list | None,
        data_request: DataRequest = DataRequest.Standard,
    ) -> dict: ...
    def __build_log_pull(
        self, record_number: int | None = None, begin_time: datetime | None = None
    ) -> dict: ...
    def close(self) -> None: ...
    def create(
        self, data_records: dict | pandas.DataFrame, overwrite: bool = False
    ) -> bool: ...
    def __create_retry_session(
        self, max_retries: int, backoff_factor: float
    ) -> requests.Session: ...
    def delete(self, record_number: int) -> bool: ...
    def __discard_empty_fields(self, input_dict: dict) -> dict: ...
    def exists(self, record_number: int) -> bool: ...
    def __known_test_record_present(self) -> bool: ...
    def last_record_number(
        self, except_for: int | list | None = ..., number_desired: int = ...
    ) -> int | list: ...
    def next_record_number(self) -> int: ...
    def pull_all_record_numbers(self) -> list[int]: ...
    def __read_config_file(self) -> None: ...
    def report(self, report_id: int | str) -> pandas.DataFrame: ...
    def retrieve(
        self,
        record_numbers: int | list | None = ...,
        data_request: DataRequest = ...,
    ) -> pandas.DataFrame: ...
    def retrieve_log(
        self, record_number: int | None = None, begin_time: datetime | None = None
    ) -> pandas.DataFrame: ...
    def update(self, new_data_records: dict | pandas.DataFrame = ...) -> bool: ...
    def version(self) -> str: ...
    def __update_one_record(
        self, new_data_record: dict, existing_record: pandas.DataFrame
    ) -> bool: ...
