"""
This module defines the SolteqTandDatabase class, which provides
an interface to interact with the Solteq Tand database.
"""

import pyodbc


class SolteqTandDatabase:
    """Handles database operations related to the Solteq Tand system."""

    def __init__(self, conn_str: str):
        """
        Initializes the SolteqTandDatabase instance.

        Args:
            conn_str (str): Connection string to the Solteq Tand database.
        """
        self.connection_string = conn_str

    def _execute_query(self, query: str, params: tuple):
        """
        Executes a SQL query with parameters and returns the results as a list of dictionaries.

        Args:
            query (str): The SQL query to execute.
            params (tuple): The parameters for the SQL query.

        Returns:
            list: A list of dictionaries, where each dictionary represents a row from the query result.
        """
        conn = pyodbc.connect(self.connection_string)
        cursor = conn.cursor()
        cursor.execute(query, params)
        rows = cursor.fetchall()
        columns = [column[0] for column in cursor.description]

        result = [dict(zip(columns, row)) for row in rows]

        return result

    def _construct_sql_statement(
        self,
        base_query,
        filters=None,
        or_filters=None,
        order_by=None,
        order_direction="ASC",
    ):  # noqa
        """
        Dynamically constructs a SQL query by applying filters.

        Args:
            base_query (str): The base SQL query with a WHERE clause.
            filters (dict, optional): Key-value pairs for AND conditions.
            or_filters (list of dict, optional): List of OR condition dictionaries.

        Returns:
            tuple: The final SQL query and the corresponding parameters.
        """
        params = []
        where_clauses = []
        COMPARATORS = {"<", "<=", ">", ">="}

        # Handling AND filters
        if filters:
            for key, value in filters.items():
                # Explicit comparator (tuple with operator and value)
                # Example: {"column": ("<", value)}
                if (
                    isinstance(value, tuple)
                    and len(value) == 2
                    and value[0] in COMPARATORS
                ):
                    op, val = value
                    where_clauses.append(f"{key} {op} ?")
                    params.append(val)

                # BETWEEN filtering (tuple of two values)
                # Example: {"column": (value1, value2)}
                elif isinstance(value, tuple) and len(value) == 2:
                    where_clauses.append(f"{key} BETWEEN ? AND ?")
                    params.extend(value)

                # IN filtering
                # Example: {"column": [value1, value2, ...]}
                elif isinstance(value, list):
                    placeholders = ", ".join("?" for _ in value)
                    where_clauses.append(f"{key} IN ({placeholders})")
                    params.extend(value)

                # LIKE filtering
                # Example: {"column": "value%"}
                elif isinstance(value, str) and "%" in value:
                    where_clauses.append(f"{key} LIKE ?")
                    params.append(value)

                # Default equality filtering
                # Example: {"column": value}
                else:
                    where_clauses.append(f"{key} = ?")
                    params.append(value)

        # Handling OR filters
        or_clauses = []
        if or_filters:
            for or_filter in or_filters:
                sub_clauses = []
                sub_params = []
                for key, value in or_filter.items():
                    if isinstance(value, list):
                        placeholders = ", ".join("?" for _ in value)
                        sub_clauses.append(f"{key} IN ({placeholders})")
                        sub_params.extend(value)
                    elif isinstance(value, str) and "%" in value:
                        sub_clauses.append(f"{key} LIKE ?")
                        sub_params.append(value)
                    else:
                        sub_clauses.append(f"{key} = ?")
                        sub_params.append(value)

                if sub_clauses:
                    or_clauses.append(f"({' OR '.join(sub_clauses)})")
                    params.extend(sub_params)

        # Adding AND filters
        if where_clauses:
            base_query += " AND " + " AND ".join(where_clauses)

        # Adding OR filters
        if or_clauses:
            base_query += " AND (" + " OR ".join(or_clauses) + ")"

        # Adding ORDER BY clause
        if order_by:
            order_direction = (
                "ASC"
                if order_direction.upper() not in ["ASC", "DESC"]
                else order_direction.upper()
            )
            base_query += f" ORDER BY {order_by} {order_direction}"

        return base_query, params

    def get_list_of_documents(
        self, filters=None, or_filters=None, order_by=None, order_direction="ASC"
    ):
        """
        Retrieves a list of documents based on the specified filters.

        Args:
            filters (dict, optional): Filtering criteria for document retrieval.
            or_filters (list of dict, optional): OR conditions for filtering.

        Returns:
            list: A list of document records matching the criteria.
        """
        base_query = """
            WITH LatestActiveDocuments AS (
                SELECT
                    ds.DocumentId,
                    ds.entityId,
                    ds.OriginalFilename,
                    ds.UniqueFilename,
                    ds.DocumentType,
                    ds.DocumentDescription,
                    ds.Priviledged,
                    ds.ContentType,
                    dss.Document_HistoryId,
                    dss.DocumentStoreStatusId,
                    dss.SentToNemSMS,
                    dss.DocumentedBy,
                    dss.Documented AS [DocumentCreatedDate],
                    dss.Decided AS [DocumentLastEditedDate],
                    ROW_NUMBER() OVER (
                        PARTITION BY ds.DocumentId
                        ORDER BY dss.Document_HistoryId DESC
                    ) AS rn
                FROM [tmtdata_prod].[dbo].[DocumentStore] ds
                JOIN DocumentStoreStatus dss ON ds.DocumentId = dss.DocumentId
            )
            SELECT
                ds.DocumentId,
                ds.entityId,
                ds.OriginalFilename,
                ds.UniqueFilename,
                ds.DocumentType,
                ds.DocumentDescription,
                ds.DocumentedBy,
                ds.DocumentCreatedDate,
                ds.DocumentLastEditedDate,
                ds.SentToNemSMS,
                ds.rn,
                ds.DocumentStoreStatusId,
                p.cpr,
                -- Protected documents (Priviledged = 1) live under a
                -- 'Protected' folder on the same share, in the same
                -- two-character bucket as the rest. Read from the normal path
                -- they come back missing, which reads as a deleted document
                -- rather than a path that was never right.
                CASE
                    WHEN ds.Priviledged = 1
                    THEN CONCAT('\\\\srvapptmt02\\WebDav\\Protected\\', SUBSTRING(UniqueFilename,0,3),'\\',UniqueFilename)
                    ELSE CONCAT('\\\\srvapptmt02\\WebDav\\', SUBSTRING(UniqueFilename,0,3),'\\',UniqueFilename)
                END AS fileSourcePath
            FROM [tmtdata_prod].[dbo].[PATIENT] p
            JOIN LatestActiveDocuments ds ON ds.entityId = p.patientId
            WHERE 1=1
        """
        final_query, params = self._construct_sql_statement(
            base_query, filters, or_filters, order_by, order_direction
        )

        return self._execute_query(final_query, params)

    def get_list_of_extern_dentist(
        self, filters=None, or_filters=None, order_by=None, order_direction="ASC"
    ):
        """
        Retrieves a list of external dentists associated with the patient.

        Args:
            filters (dict, optional): Filtering criteria for external dentists.
            or_filters (list of dict, optional): OR conditions for filtering.

        Returns:
            list: A list of external dentist records.
        """
        base_query = """
            SELECT	p.[patientId]
                    ,p.[cpr]
                    ,p.[privateClinicId]
                    ,c.[contractorId]
                    ,c.[isPrimary]
                    ,c.[name]
                    ,c.[streetAddress]
                    ,c.[zip]
                    ,c.[phoneNumber]
            FROM	[tmtdata_prod].[dbo].[PATIENT] p
            JOIN	[CLINIC] c on c.clinicId = p.privateClinicId
            WHERE	1=1
        """
        final_query, params = self._construct_sql_statement(
            base_query, filters, or_filters, order_by, order_direction
        )
        return self._execute_query(final_query, params)

    def get_list_of_bookings(
        self, filters=None, or_filters=None, order_by=None, order_direction="ASC"
    ):
        """
        Retrieves a list of bookings for the specified patient.

        Args:
            filters (dict, optional): Filtering criteria for booking retrieval.
            or_filters (list of dict, optional): OR conditions for filtering.

        Returns:
            list: A list of booking records.
        """
        base_query = """
            SELECT  b.StartTime,
                    b.EndTime,
                    b.PatientNotified,
                    b.PatientNotifiedVia,
                    b.BookingText,
                    b.Warnings,
                    b.CreatedDateTime,
                    b.LastModifiedDateTime,
                    bt.Description,
                    bt.PrinterFriendlyText
            FROM [tmtdata_prod].[dbo].[BOOKING] b
            JOIN PATIENT p on p.patientId = b.patientId
            JOIN BOOKINGTYPE bt on bt.BookingTypeID = b.BookingTypeID
            WHERE	1=1
        """
        final_query, params = self._construct_sql_statement(
            base_query, filters, or_filters, order_by, order_direction
        )

        return self._execute_query(final_query, params)

    def get_list_of_events(
        self, filters=None, or_filters=None, order_by=None, order_direction="ASC"
    ):
        """
        Retrieves a list of events related to the patient.

        Args:
            filters (dict, optional): Filtering criteria for event retrieval.
            or_filters (list of dict, optional): OR conditions for filtering.

        Returns:
            list: A list of event records matching the criteria.
        """
        base_query = """
            SELECT  e.[eventId],
                    e.[type],
                    e.[currentStateText],
                    e.[currentStateDate],
                    e.[timestamp],
                    e.[clinicId],
                    c.name,
                    e.[entityId],
                    e.[eventTriggerDate],
                    p.cpr,
                    CONCAT(p.firstName, ' ', p.lastName) as fullName,
                    e.archived
            FROM [tmtdata_prod].[dbo].[EVENT] e
            JOIN [tmtdata_prod].[dbo].[PATIENT] p ON p.patientId = e.entityId
            JOIN [tmtdata_prod].[dbo].[CLINIC] c ON c.clinicId = e.clinicId
            WHERE	1=1
        """
        final_query, params = self._construct_sql_statement(
            base_query, filters, or_filters, order_by, order_direction
        )
        return self._execute_query(final_query, params)

    def get_documents(self, cpr: str, document_name: str, created_after=None):
        """
        Return documents journalised for the citizen whose filename matches
        document_name (LIKE), restricted to the latest active version, optionally
        only those created on/after created_after.

        Args:
            cpr (str): The citizen's CPR number.
            document_name (str): Filename fragment to match (LIKE).
            created_after (datetime, optional): If given, only documents created on/after this date.

        Returns:
            list: Matching document records (may be empty).
        """
        filters = {
            "p.cpr": cpr,
            "ds.OriginalFilename": f"%{document_name}%",
            "ds.rn": "1",
            "ds.DocumentStoreStatusId": "1",
        }

        if created_after is not None:
            filters["ds.DocumentCreatedDate"] = (">=", created_after)

        return self.get_list_of_documents(filters=filters)

    def get_list_of_primary_dental_clinics(
        self, filters=None, or_filters=None, order_by=None, order_direction="ASC"
    ):
        """
        Retrieves details of the primary dental clinics associated with the patient.

        Args:
            filters (dict, optional): Filtering criteria for clinic retrieval.
            or_filters (list of dict, optional): OR conditions for filtering.

        Returns:
            list: A list of primary dental clinic details.
        """
        base_query = """
            SELECT  p.cpr,
                    p.patientId,
                    p.firstName,
                    p.lastName,
                    p.preferredDentalClinicId,
                    p.isPreferredDentalClinicLocked,
                    c.name AS preferredDentalClinicName,
                    k.text AS patientStatus,
                    d.name AS clinicianName
            FROM [tmtdata_prod].[dbo].[PATIENT] p
            JOIN [tmtdata_prod].[dbo].[CLINIC] c ON c.clinicId = p.preferredDentalClinicId
            JOIN [tmtdata_prod].[dbo].[KEYWORD] k ON k.keywordId = 'patientStatus' AND k.[value] = p.patientStatus
            LEFT JOIN [tmtdata_prod].[dbo].[DENTIST] d ON d.dentistId = p.dentistId
            WHERE	1=1
        """
        final_query, params = self._construct_sql_statement(
            base_query, filters, or_filters, order_by, order_direction
        )
        return self._execute_query(final_query, params)

    def get_list_of_journal_notes(
        self, filters=None, or_filters=None, order_by=None, order_direction="ASC"
    ):
        """
        Retrieves journal notes associated with the specified patient.

        Args:
            filters (dict, optional): Filtering criteria for journal note retrieval.
            or_filters (list of dict, optional): OR conditions for filtering.

        Returns:
            list: A list of journal notes matching the criteria.
        """
        base_query = """
            SELECT
                dn.Beskrivelse,
                ds.Dokumenteret,
                ds.Besluttet,
                ds.Art,
                ds.EjerArt
            FROM
                [tmtdata_prod].[dbo].[Forloeb] f
            JOIN
                [tmtdata_prod].[dbo].[ForloebSymbolisering] fs ON fs.ForloebID = f.ForloebID
            JOIN
                [tmtdata_prod].[dbo].[DiagnoseStatus] ds ON ds.GEpjID = fs.DiagnoseID
            JOIN
                [tmtdata_prod].[dbo].[DiagnostikNotat] dn ON dn.KontekstID = ds.KontekstID
            JOIN
                [tmtdata_prod].[dbo].[PATIENT] p ON p.patientId = f.patientId
            WHERE	1=1
        """
        final_query, params = self._construct_sql_statement(
            base_query, filters, or_filters, order_by, order_direction
        )
        return self._execute_query(final_query, params)

    def get_list_of_clinics(
        self, filters=None, or_filters=None, order_by=None, order_direction="ASC"
    ):
        """
        Retrieves a list of clinics.

        Args:
            filters (dict, optional): Filtering criteria for external dentists.
            or_filters (list of dict, optional): OR conditions for filtering.

        Returns:
            list: A list of external dentist records.
        """
        base_query = """
            SELECT
                clinicId
                ,name
                ,type
                ,streetAddress
                ,countyCode
                ,zip
                ,phoneNumber
                ,contractorId
            FROM
                [tmtdata_prod].[dbo].[CLINIC]
            WHERE	1=1
        """
        final_query, params = self._construct_sql_statement(
            base_query, filters, or_filters, order_by, order_direction
        )
        return self._execute_query(final_query, params)

    def get_list_of_sub_journal_notes(
        self, filters=None, or_filters=None, order_by=None, order_direction="ASC"
    ):
        """
        Retrieves sub journal notes associated with the specified patient.

        Args:
            filters (dict, optional): Filtering criteria for sub journal note retrieval.
            or_filters (list of dict, optional): OR conditions for filtering.

        Returns:
            list: A list of sub journal notes matching the criteria.
        """
        base_query = """
            SELECT
                ivn.Beskrivelse,
                ivs.Dokumenteret,
                ivs.Besluttet,
                ivn.Art,
                ivs.EjerArt
            FROM
                [tmtdata_prod].[dbo].[Intervention] it
            JOIN
                [tmtdata_prod].[dbo].[InterventionsStatus] ivs ON ivs.GEpjID = it.InterventionID
            JOIN
                [tmtdata_prod].[dbo].[InterventionsNotat] ivn ON ivn.KontekstID = ivs.KontekstID
            JOIN
                [tmtdata_prod].[dbo].[PATIENT] p ON p.patientId = it.patientId
            WHERE	1=1
        """
        final_query, params = self._construct_sql_statement(
            base_query, filters, or_filters, order_by, order_direction
        )
        return self._execute_query(final_query, params)
